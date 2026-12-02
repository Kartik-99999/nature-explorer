"""Deterministic adversarial test fixtures for candidate completeness and spatial accuracy.

Covers:
1. Point node within radius.
2. Point node just outside radius.
3. Long river way whose geometry intersects circle but center lies outside.
4. Large lake polygon whose geometry intersects circle but center lies outside.
5. Feature whose bounding box intersects circle while geometry remains entirely outside.
6. Feature with no bounding box.
7. Feature with malformed/inverted bounding box.
8. Feature returned by exact-radius Overpass query.
9. Feature reused from larger-radius cached query.
10. Boundary-uncertain feature (Haversine vs Geodesic discrepancy).
11. Natural freshwater spring (natural=spring).
12. Untyped natural water (natural=water without water=*).
13. Industrial wastewater pond (natural=water, water=wastewater).
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


def fixture_point_node_inside_radius() -> Dict[str, Any]:
    """1. Point node strictly inside radius (2.5 km from origin, radius 5.0 km)."""
    # Origin: (30.8350, 76.9350). Point: (30.8575, 76.9350) -> ~2.50 km North
    return {
        "type": "node",
        "id": 10001,
        "lat": 30.8575,
        "lon": 76.9350,
        "tags": {"natural": "peak", "name": "Eagle Peak"},
    }


def fixture_point_node_outside_radius() -> Dict[str, Any]:
    """2. Point node strictly outside radius (5.5 km from origin, radius 5.0 km)."""
    # Point: (30.8845, 76.9350) -> ~5.50 km North
    return {
        "type": "node",
        "id": 10002,
        "lat": 30.8845,
        "lon": 76.9350,
        "tags": {"natural": "peak", "name": "Distant Ridge Summit"},
    }


def fixture_long_river_way_center_outside() -> Dict[str, Any]:
    """3. Long river way: nearest point 1.0 km, farthest 7.0 km, center at 4.0 km (radius 3.0 km)."""
    # Way extends from (30.8440, 76.9350) [1.0 km] to (30.8980, 76.9350) [7.0 km]
    # Center is at (30.8710, 76.9350) [4.0 km from origin]
    return {
        "type": "way",
        "id": 20001,
        "center": {"lat": 30.8710, "lon": 76.9350},
        "bounds": {"minlat": 30.8440, "minlon": 76.9340, "maxlat": 30.8980, "maxlon": 76.9360},
        "tags": {"waterway": "river", "name": "Kaushalya River Upper Trunk"},
        "nearest_geometry_dist_m": 1000.0,
        "upstream_query_radius_m": 3000,
    }


def fixture_large_lake_polygon_center_outside() -> Dict[str, Any]:
    """4. Large lake relation: shoreline 2.0 km, farthest 8.0 km, center at 5.0 km (radius 3.5 km)."""
    return {
        "type": "relation",
        "id": 30001,
        "center": {"lat": 30.8800, "lon": 76.9350}, # 5.0 km
        "bounds": {"minlat": 30.8530, "minlon": 76.9200, "maxlat": 30.9070, "maxlon": 76.9500},
        "tags": {"natural": "water", "water": "lake", "name": "Shivalik Alpine Reservoir"},
        "nearest_geometry_dist_m": 2000.0,
        "upstream_query_radius_m": 3500,
    }


def fixture_bbox_intersects_but_geometry_outside() -> Dict[str, Any]:
    """5. Feature whose bounding box intersects 2.0 km circle, but geometry is entirely at 2.5 km."""
    # Bbox minlat touches 1.5 km, but actual crescent geometry curves around origin at 2.5 km
    return {
        "type": "way",
        "id": 20002,
        "center": {"lat": 30.8575, "lon": 76.9350}, # 2.5 km
        "bounds": {"minlat": 30.8485, "minlon": 76.9100, "maxlat": 30.8665, "maxlon": 76.9600}, # minlat is ~1.5 km
        "tags": {"natural": "wood", "name": "Horseshoe Crescent Woods"},
        "nearest_geometry_dist_m": 2500.0,
        "upstream_query_radius_m": 5000,
    }


def fixture_feature_no_bounding_box() -> Dict[str, Any]:
    """6. Feature with center coordinates but no bounding box."""
    return {
        "type": "way",
        "id": 20003,
        "center": {"lat": 30.8530, "lon": 76.9350}, # 2.0 km
        "tags": {"waterway": "stream", "name": "Village Brook"},
    }


def fixture_malformed_bounding_box() -> Dict[str, Any]:
    """7. Feature with malformed/inverted bounding box (min > max)."""
    return {
        "type": "way",
        "id": 20004,
        "center": {"lat": 30.8530, "lon": 76.9350},
        "bounds": {"minlat": 30.9000, "minlon": 77.0000, "maxlat": 30.8000, "maxlon": 76.8000},
        "tags": {"natural": "wood", "name": "Anomalous Survey Wood"},
    }


def fixture_feature_exact_radius_query() -> Dict[str, Any]:
    """8. Feature returned by exact-radius 3000m Overpass query with center at 3500m."""
    return {
        "type": "way",
        "id": 20005,
        "center": {"lat": 30.8665, "lon": 76.9350}, # 3.5 km
        "tags": {"waterway": "river", "name": "Ghaggar River Reach"},
        "upstream_query_radius_m": 3000,
        "nearest_geometry_dist_m": 1200.0,
    }


def fixture_feature_larger_radius_cache_reuse() -> Dict[str, Any]:
    """9. Feature cached from a 10km query with center at 5.5km, evaluated for a 3km query."""
    return {
        "type": "way",
        "id": 20006,
        "center": {"lat": 30.8845, "lon": 76.9350}, # 5.5 km
        "tags": {"waterway": "river", "name": "Upper Watershed River"},
        "upstream_query_radius_m": 10000,
        "nearest_geometry_dist_m": 4200.0, # Outside 3km
    }


def fixture_boundary_uncertain_feature() -> Dict[str, Any]:
    """10. Feature at the boundary threshold: 4995m Vincenty vs 5009m Haversine (radius 5000m)."""
    # Origin: (30.8350, 76.9350). Target North: (30.88009, 76.9350)
    # Haversine calculates ~5014m (> 5000m) while Vincenty calculates ~4999m (<= 5000m)
    return {
        "type": "node",
        "id": 10003,
        "lat": 30.88009,
        "lon": 76.9350,
        "tags": {"natural": "peak", "name": "Boundary Threshold Peak"},
    }


def fixture_natural_spring_feature() -> Dict[str, Any]:
    """11. Natural freshwater spring tagged natural=spring."""
    return {
        "type": "node",
        "id": 10004,
        "lat": 30.8450,
        "lon": 76.9350,
        "tags": {"natural": "spring", "name": "Chandi Devi Holy Spring"},
    }


def fixture_untyped_natural_water() -> Dict[str, Any]:
    """12. Legitimate lake/tarn with natural=water and missing water=* sub-tag."""
    return {
        "type": "way",
        "id": 20007,
        "center": {"lat": 30.8500, "lon": 76.9350},
        "tags": {"natural": "water", "name": "Kalka Hilltop Lake"},
    }


def fixture_industrial_wastewater_pond() -> Dict[str, Any]:
    """13. Active industrial wastewater pond."""
    return {
        "type": "way",
        "id": 20008,
        "center": {"lat": 30.8400, "lon": 76.9350},
        "tags": {"natural": "water", "water": "wastewater", "landuse": "industrial", "name": "Factory Settling Pond"},
    }
