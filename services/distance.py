"""Geographic distance calculation and radius filtering service.

This module implements the Haversine formula for calculating point-to-point
great-circle (straight-line) distances across the spherical surface of the Earth.

IMPORTANT GEOSPATIAL DISTINCTIONS:
1. Straight-line vs. Road Distance:
   The distance calculated here is straight-line ("as the crow flies") across the globe.
   It does NOT account for road networks, terrain contours, hiking trails, or physical
   barriers (e.g., rivers without bridges or steep cliffs). Road and walking distances
   are always greater than or equal to straight-line distance.
2. Representative Point vs. Full Geometry:
   For area or linear features (e.g., a 20 km river way or a 5 sq km lake relation),
   distance is calculated to the feature's representative coordinate (center point or
   seed node) rather than the nearest edge or shoreline. A feature's boundary may be
   closer than the representative point suggests.
"""

from __future__ import annotations

import math
from typing import Tuple

from models.coordinates import (
    MAX_LATITUDE,
    MAX_LONGITUDE,
    MIN_LATITUDE,
    MIN_LONGITUDE,
    validate_coordinates,
)

# Standard mean radius of the Earth recommended by the International Union
# of Geodesy and Geophysics (IUGG), in kilometres.
EARTH_RADIUS_KM: float = 6371.0088


def calculate_haversine_distance(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    radius_km: float = EARTH_RADIUS_KM,
) -> float:
    """Calculate the great-circle distance between two geographic points in kilometres.

    Uses the Haversine formula with safe boundary clamping to eliminate floating-point
    domain errors at exact antipode or identical positions.

    Args:
        lat1: Latitude of origin in decimal degrees.
        lon1: Longitude of origin in decimal degrees.
        lat2: Latitude of destination in decimal degrees.
        lon2: Longitude of destination in decimal degrees.
        radius_km: Earth radius constant in kilometres (defaults to EARTH_RADIUS_KM).

    Returns:
        Great-circle distance in kilometres. Returns 0.0 for identical coordinates.

    Raises:
        ValueError: If any coordinate is outside valid bounds or radius_km <= 0.
        TypeError: If coordinates are not numeric.
    """
    validate_coordinates(lat1, lon1)
    validate_coordinates(lat2, lon2)

    if radius_km <= 0:
        raise ValueError(f"Earth radius must be positive, got {radius_km}")

    # Fast-path for identical coordinates
    if lat1 == lat2 and lon1 == lon2:
        return 0.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    # haversine(theta) = sin^2(delta_phi/2) + cos(phi1)*cos(phi2)*sin^2(delta_lambda/2)
    sin_half_dphi = math.sin(delta_phi / 2.0)
    sin_half_dlambda = math.sin(delta_lambda / 2.0)

    a = (sin_half_dphi * sin_half_dphi) + (
        math.cos(phi1) * math.cos(phi2) * sin_half_dlambda * sin_half_dlambda
    )

    # Floating-point safety: clamp 'a' to [0.0, 1.0] to prevent math domain error in sqrt
    a = max(0.0, min(1.0, a))

    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return radius_km * c


def is_within_radius(
    center_lat: float,
    center_lon: float,
    point_lat: float,
    point_lon: float,
    radius_km: float,
) -> bool:
    """Determine whether a target point falls within the declared search radius.

    The boundary condition is inclusive: distance <= radius_km.

    Args:
        center_lat: Center latitude.
        center_lon: Center longitude.
        point_lat: Target point latitude.
        point_lon: Target point longitude.
        radius_km: Search radius in kilometres (must be > 0).

    Returns:
        True if the point lies within the radius, False otherwise.

    Raises:
        ValueError: If radius_km <= 0 or coordinates are invalid.
    """
    if radius_km <= 0:
        raise ValueError(f"Radius must be strictly positive, got {radius_km}")

    dist = calculate_haversine_distance(center_lat, center_lon, point_lat, point_lon)
    return dist <= radius_km
