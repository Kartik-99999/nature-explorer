"""Geographic accuracy, geodesic distance, and spatial inclusion service.

This module provides high-precision distance metrics and spatial inclusion analysis
for OpenStreetMap features in Nature Explorer:
1. Haversine Great-Circle distance (spherical model).
2. Vincenty's Inverse Geodesic formula on the WGS84 ellipsoid.
3. Bounding-box minimum distance (lower bound on feature geometry distance).
4. Spatial inclusion classification distinguishing verified points, extended geometries,
   and boundary uncertainty.
"""

from __future__ import annotations

from enum import Enum
import math
from typing import Dict, List, Optional, Tuple

from models.completeness import SpatialInclusionStatus
from models.coordinates import validate_coordinates

# Earth constants
EARTH_RADIUS_M: float = 6371008.8  # IUGG mean spherical radius in metres
WGS84_A: float = 6378137.0         # WGS84 semi-major axis (metres)
WGS84_B: float = 6356752.314245    # WGS84 semi-minor axis (metres)
WGS84_F: float = 1.0 / 298.257223563 # WGS84 flattening


def calculate_haversine_distance_m(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    radius_m: float = EARTH_RADIUS_M,
) -> float:
    """Calculate great-circle distance between two coordinates in metres."""
    validate_coordinates(lat1, lon1)
    validate_coordinates(lat2, lon2)

    if lat1 == lat2 and lon1 == lon2:
        return 0.0

    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    sin_half_dphi = math.sin(delta_phi / 2.0)
    sin_half_dlambda = math.sin(delta_lambda / 2.0)

    a = (sin_half_dphi * sin_half_dphi) + (
        math.cos(phi1) * math.cos(phi2) * sin_half_dlambda * sin_half_dlambda
    )
    a = max(0.0, min(1.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return radius_m * c


def calculate_vincenty_distance_m(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    max_iter: int = 20,
    tol: float = 1e-12,
) -> float:
    """Calculate exact geodesic distance on the WGS84 ellipsoid using Vincenty's inverse method.

    Precision: Sub-millimetre accuracy for non-antipodal coordinates.
    Falls back to Haversine if convergence fails (e.g. nearly antipodal points).
    """
    validate_coordinates(lat1, lon1)
    validate_coordinates(lat2, lon2)

    if lat1 == lat2 and lon1 == lon2:
        return 0.0

    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    L = math.radians(lon2 - lon1)

    U1 = math.atan((1.0 - WGS84_F) * math.tan(phi1))
    U2 = math.atan((1.0 - WGS84_F) * math.tan(phi2))
    sinU1, cosU1 = math.sin(U1), math.cos(U1)
    sinU2, cosU2 = math.sin(U2), math.cos(U2)

    lam = L
    for _ in range(max_iter):
        sinLam = math.sin(lam)
        cosLam = math.cos(lam)
        sinSigma = math.sqrt(
            (cosU2 * sinLam) ** 2 + (cosU1 * sinU2 - sinU1 * cosU2 * cosLam) ** 2
        )
        if sinSigma == 0.0:
            return 0.0  # Coincident points

        cosSigma = sinU1 * sinU2 + cosU1 * cosU2 * cosLam
        sigma = math.atan2(sinSigma, cosSigma)
        sinAlpha = (cosU1 * cosU2 * sinLam) / sinSigma
        cos2Alpha = 1.0 - sinAlpha**2
        cos2SigmaM = (
            cosSigma - 2.0 * sinU1 * sinU2 / cos2Alpha if cos2Alpha != 0.0 else 0.0
        )
        C = (WGS84_F / 16.0) * cos2Alpha * (4.0 + WGS84_F * (4.0 - 3.0 * cos2Alpha))
        lamPrev = lam
        lam = L + (1.0 - C) * WGS84_F * sinAlpha * (
            sigma
            + C
            * sinSigma
            * (cos2SigmaM + C * cosSigma * (-1.0 + 2.0 * cos2SigmaM**2))
        )
        if abs(lam - lamPrev) < tol:
            break
    else:
        # Failed to converge (e.g. antipodal points); fallback to Haversine
        return calculate_haversine_distance_m(lat1, lon1, lat2, lon2)

    uSq = cos2Alpha * (WGS84_A**2 - WGS84_B**2) / (WGS84_B**2)
    A = 1.0 + (uSq / 16384.0) * (
        4096.0 + uSq * (-768.0 + uSq * (320.0 - 175.0 * uSq))
    )
    B = (uSq / 1024.0) * (256.0 + uSq * (-128.0 + uSq * (74.0 - 47.0 * uSq)))
    dSigma = (
        B
        * sinSigma
        * (
            cos2SigmaM
            + 0.25
            * B
            * (
                cosSigma * (-1.0 + 2.0 * cos2SigmaM**2)
                - (B / 6.0)
                * cos2SigmaM
                * (-3.0 + 4.0 * sinSigma**2)
                * (-3.0 + 4.0 * cos2SigmaM**2)
            )
        )
    )
    return WGS84_B * A * (sigma - dSigma)


def calculate_bbox_min_distance_m(
    center_lat: float,
    center_lon: float,
    min_lat: float,
    min_lon: float,
    max_lat: float,
    max_lon: float,
) -> float:
    """Calculate the minimum possible distance from a query point to a bounding box.

    Mathematically, this provides a rigorous lower bound:
    min_dist(center, geometry) >= min_dist(center, bounding_box).
    If this distance > radius_m, the geometry CANNOT be inside the radius.
    """
    validate_coordinates(center_lat, center_lon)
    validate_coordinates(min_lat, min_lon)
    validate_coordinates(max_lat, max_lon)

    if min_lat > max_lat or min_lon > max_lon:
        raise ValueError(f"Malformed bounding box: min ({min_lat}, {min_lon}) > max ({max_lat}, {max_lon})")

    # Clamp center to the nearest point on the rectangle
    nearest_lat = max(min_lat, min(center_lat, max_lat))
    nearest_lon = max(min_lon, min(center_lon, max_lon))

    # If the center is inside the bounding box, the minimum distance to the box is 0.0
    if nearest_lat == center_lat and nearest_lon == center_lon:
        return 0.0

    return calculate_haversine_distance_m(center_lat, center_lon, nearest_lat, nearest_lon)


def classify_spatial_inclusion(
    query_lat: float,
    query_lon: float,
    radius_m: float,
    feature_lat: float,
    feature_lon: float,
    geometry_type: str,
    upstream_query_radius_m: Optional[float] = None,
    bounds: Optional[Tuple[float, float, float, float]] = None,
    uncertainty_margin_m: float = 15.0,
    nearest_geometry_dist_m: Optional[float] = None,
) -> Tuple[SpatialInclusionStatus, float, Dict[str, Any]]:
    """Determine the spatial inclusion status and effective distance for a feature.

    Args:
        query_lat: Search origin latitude.
        query_lon: Search origin longitude.
        radius_m: Search radius in metres.
        feature_lat: Representative latitude (node or centroid).
        feature_lon: Representative longitude.
        geometry_type: 'node_point', 'way_center', or 'relation_center'.
        upstream_query_radius_m: The radius of the Overpass query that returned this item.
        bounds: Optional (minlat, minlon, maxlat, maxlon) bounding box.
        uncertainty_margin_m: Boundary uncertainty margin (defaults to 15m).
        nearest_geometry_dist_m: Exact measured nearest distance to physical geometry, if available.

    Returns:
        Tuple of (SpatialInclusionStatus, effective_distance_m, metadata_dict).
    """
    center_dist_m = calculate_haversine_distance_m(query_lat, query_lon, feature_lat, feature_lon)
    meta: Dict[str, Any] = {
        "center_distance_m": round(center_dist_m, 2),
        "geometry_type": geometry_type,
    }
    if nearest_geometry_dist_m is not None:
        meta["nearest_geometry_distance_m"] = round(nearest_geometry_dist_m, 2)

    # 1. Point node: exact representative point geometry
    if geometry_type == "node_point":
        if abs(center_dist_m - radius_m) <= uncertainty_margin_m:
            status = SpatialInclusionStatus.BOUNDARY_UNCERTAIN
        elif center_dist_m <= radius_m:
            status = SpatialInclusionStatus.VERIFIED_INSIDE
        else:
            status = SpatialInclusionStatus.VERIFIED_OUTSIDE
        return status, center_dist_m, meta

    # 2. Extended feature (way/relation) whose center is strictly inside the radius
    if center_dist_m <= radius_m:
        meta["is_center_in_radius"] = True
        eff_dist = nearest_geometry_dist_m if nearest_geometry_dist_m is not None else center_dist_m
        return SpatialInclusionStatus.VERIFIED_INSIDE, eff_dist, meta

    # 3. Extended feature whose center is OUTSIDE the radius
    meta["is_center_in_radius"] = False

    # Check if exact nearest geometry is provided
    if nearest_geometry_dist_m is not None:
        if nearest_geometry_dist_m <= radius_m:
            return SpatialInclusionStatus.EXTENDED_GEOMETRY_INTERSECTING, nearest_geometry_dist_m, meta
        else:
            return SpatialInclusionStatus.VERIFIED_OUTSIDE, nearest_geometry_dist_m, meta

    # Check if bounds are available to prove exclusion or bounding box lower bound
    bbox_dist_m: Optional[float] = None
    if bounds is not None:
        try:
            min_lat, min_lon, max_lat, max_lon = bounds
            bbox_dist_m = calculate_bbox_min_distance_m(
                query_lat, query_lon, min_lat, min_lon, max_lat, max_lon
            )
            meta["bbox_min_distance_m"] = round(bbox_dist_m, 2)
            if bbox_dist_m > radius_m:
                # Rigorous geometric proof: even the bounding box does not intersect the search circle
                return SpatialInclusionStatus.VERIFIED_OUTSIDE, bbox_dist_m, meta
        except ValueError:
            meta["bounds_malformed"] = True

    # Check upstream query provenance
    if upstream_query_radius_m is not None:
        meta["upstream_query_radius_m"] = upstream_query_radius_m
        if upstream_query_radius_m <= radius_m:
            # Overpass evaluated (around: upstream_query_radius_m) and proved intersection!
            status = SpatialInclusionStatus.EXTENDED_GEOMETRY_INTERSECTING
            # Effective distance is best lower bound (bbox min if available, bounded by radius_m)
            eff_dist = bbox_dist_m if bbox_dist_m is not None else min(center_dist_m, radius_m)
            return status, eff_dist, meta
        else:
            # Reused from a larger-radius query (e.g. cached 10km query, now asking 3km).
            # The feature intersected 10km, but may not intersect 3km.
            status = SpatialInclusionStatus.UNCERTAIN_CACHE_REUSE
            eff_dist = bbox_dist_m if bbox_dist_m is not None else center_dist_m
            return status, eff_dist, meta

    # Default fallback when provenance and bounds are absent
    if bbox_dist_m is not None and bbox_dist_m <= radius_m:
        status = SpatialInclusionStatus.UNCERTAIN_CACHE_REUSE
        return status, bbox_dist_m, meta

    status = SpatialInclusionStatus.VERIFIED_OUTSIDE if center_dist_m > radius_m else SpatialInclusionStatus.VERIFIED_INSIDE
    return status, center_dist_m, meta
