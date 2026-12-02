"""Synthetic geographic test fixtures with ground-truth cluster labels.

Constructed for Phase 2 & Phase 3 of the Nature Explorer diversity and identity resolution investigation:
- Contiguous linear river segments (Ghaggar River).
- Disconnected rivers with identical names 35 km away.
- Unnamed streams (connected vs disconnected).
- Adjacent forest parcels split by road.
- Separate nearby lakes (must NOT merge).
- Multi-representation overlaps (node, way, relation).
- Distinct hill peaks.
- Incomplete / malformed geometries.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class SyntheticElement:
    raw_osm: Dict[str, Any]
    ground_truth_cluster: Optional[str]  # None if malformed/unusable
    terrain_category: str
    expected_valid: bool


def generate_synthetic_diversity_dataset(
    center_lat: float = 30.7333,
    center_lon: float = 76.7794,
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Generate synthetic Overpass raw elements and ground-truth mapping.

    Returns:
        Tuple of:
        - raw_elements: list of Overpass element dictionaries.
        - ground_truth_map: dict mapping stable OSM id '{type}/{id}' to ground_truth_cluster_id.
    """
    elements: List[Dict[str, Any]] = []
    ground_truth: Dict[str, str] = {}

    # 1. Ghaggar River — 12 contiguous segments (1.0 km to 3.2 km from center)
    for i in range(1, 13):
        osm_id = 1000 + i
        # Successive connected segments along a line
        lat = center_lat + 0.010 + (i * 0.002)
        lon = center_lon + 0.010 + (i * 0.003)
        start_pt = (lat - 0.001, lon - 0.0015)
        end_pt = (lat + 0.001, lon + 0.0015)
        elem = {
            "type": "way",
            "id": osm_id,
            "center": {"lat": round(lat, 6), "lon": round(lon, 6)},
            "bounds": {
                "minlat": min(start_pt[0], end_pt[0]),
                "minlon": min(start_pt[1], end_pt[1]),
                "maxlat": max(start_pt[0], end_pt[0]),
                "maxlon": max(start_pt[1], end_pt[1]),
            },
            "tags": {
                "waterway": "river",
                "name": "Ghaggar River",
                "natural": "water",
            },
        }
        elements.append(elem)
        ground_truth[f"way/{osm_id}"] = "cluster_ghaggar_river_main"

    # 2. Distant River with IDENTICAL name (35 km away, must NOT merge with main river)
    for i in range(1, 3):
        osm_id = 1050 + i
        lat = center_lat + 0.300 + (i * 0.002)
        lon = center_lon + 0.250 + (i * 0.002)
        elem = {
            "type": "way",
            "id": osm_id,
            "center": {"lat": round(lat, 6), "lon": round(lon, 6)},
            "tags": {
                "waterway": "river",
                "name": "Ghaggar River",
            },
        }
        elements.append(elem)
        ground_truth[f"way/{osm_id}"] = "cluster_ghaggar_distant_tributary"

    # 3. Unnamed Stream A — 3 contiguous segments (2.5 km from center)
    for i in range(1, 4):
        osm_id = 2000 + i
        lat = center_lat - 0.020 + (i * 0.001)
        lon = center_lon + 0.015 + (i * 0.001)
        elem = {
            "type": "way",
            "id": osm_id,
            "center": {"lat": round(lat, 6), "lon": round(lon, 6)},
            "tags": {"waterway": "stream"},
        }
        elements.append(elem)
        ground_truth[f"way/{osm_id}"] = "cluster_unnamed_stream_A"

    # 4. Unnamed Stream B — 2 contiguous segments (10 km away from Stream A, must NOT merge with Stream A)
    for i in range(1, 3):
        osm_id = 2010 + i
        lat = center_lat + 0.080 + (i * 0.001)
        lon = center_lon - 0.060 + (i * 0.001)
        elem = {
            "type": "way",
            "id": osm_id,
            "center": {"lat": round(lat, 6), "lon": round(lon, 6)},
            "tags": {"waterway": "stream"},
        }
        elements.append(elem)
        ground_truth[f"way/{osm_id}"] = "cluster_unnamed_stream_B"

    # 5. Morni Reserve Forest — 4 adjacent polygons split by roads
    for i in range(1, 5):
        osm_id = 3000 + i
        lat = center_lat + 0.040 + (i * 0.002)
        lon = center_lon + 0.050 + ((i % 2) * 0.003)
        elem = {
            "type": "way",
            "id": osm_id,
            "center": {"lat": round(lat, 6), "lon": round(lon, 6)},
            "tags": {
                "landuse": "forest",
                "name": "Morni Hills Reserve Forest",
            },
        }
        elements.append(elem)
        ground_truth[f"way/{osm_id}"] = "cluster_morni_forest"

    # 6. Separate Nearby Lakes — Lake Sukhna vs Small Regulating Lake (400m apart, must remain separate)
    elements.append({
        "type": "way",
        "id": 4001,
        "center": {"lat": 30.7425, "lon": 76.8183},
        "tags": {"natural": "water", "water": "lake", "name": "Sukhna Lake"},
    })
    ground_truth["way/4001"] = "cluster_sukhna_lake"

    elements.append({
        "type": "way",
        "id": 4002,
        "center": {"lat": 30.7455, "lon": 76.8220},
        "tags": {"natural": "water", "water": "lake", "name": "Sukhna Regulating Basin"},
    })
    ground_truth["way/4002"] = "cluster_sukhna_regulating_basin"

    # 7. Distinct Hill Summits (3 peaks at different locations)
    peaks = [
        (5001, 30.7900, 76.8900, "Tipra Peak"),
        (5002, 30.8200, 76.9200, "Karoh Hill"),
        (5003, 30.8500, 76.9500, "Nahan Summit"),
    ]
    for osm_id, lat, lon, name in peaks:
        elements.append({
            "type": "node",
            "id": osm_id,
            "lat": lat,
            "lon": lon,
            "tags": {"natural": "peak", "name": name},
        })
        ground_truth[f"node/{osm_id}"] = f"cluster_peak_{osm_id}"

    # 8. Malformed / Incomplete Elements (must be rejected by normalizer)
    elements.append({"type": "way", "id": 6001, "tags": {"waterway": "river"}})  # Missing center
    elements.append({"type": "node", "id": 6002, "lat": 999.0, "lon": 76.0, "tags": {"natural": "peak"}})  # Out of bounds
    elements.append({"type": "invalid_type", "id": 6003})  # Malformed type

    return elements, ground_truth
