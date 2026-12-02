"""Data models representing geographic places and search query results.

This module provides normalized dataclasses for places discovered via OpenStreetMap/Overpass
and the structured search result response envelope.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Place:
    """Normalized representation of a geographic feature discovered from OpenStreetMap.

    Attributes:
        id: Stable global identifier formatted as '{osm_type}/{osm_id}'.
        osm_type: OpenStreetMap entity type ('node', 'way', 'relation').
        osm_id: OpenStreetMap numeric identifier.
        name: Extracted primary name, or None if the feature is unnamed in OSM.
        display_name: Formatted label for user interfaces, with honest fallback for unnamed features.
        terrain_category: Canonical terrain ID (e.g., 'rivers', 'lakes', 'forests').
        latitude: Representative latitude in decimal degrees.
        longitude: Representative longitude in decimal degrees.
        tags: Preserved raw OSM tags relevant for provenance, verification, and filtering.
        source_url: Direct OpenStreetMap browse URL for source verification.
        geometry_type: Origin of representative coordinate ('node_point', 'way_center', 'relation_center').
        retrieval_timestamp: ISO 8601 UTC timestamp of data retrieval.
        distance_km: Straight-line distance from query coordinates in kilometres.
        distance_method: Declared distance calculation algorithm ('haversine_representative_point').
        access_status: Accessibility classification ('unknown', 'public', 'permissive', 'restricted').
        access_evidence: OSM tags or rationale supporting the access status.
        warnings: Informational flags (e.g. representative center approximation, unverified legal access).
    """

    id: str
    osm_type: str
    osm_id: int
    name: Optional[str]
    display_name: str
    terrain_category: str
    latitude: float
    longitude: float
    tags: Dict[str, str] = field(default_factory=dict)
    source_url: str = ""
    geometry_type: str = "node_point"
    retrieval_timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    distance_km: Optional[float] = None
    distance_method: str = "haversine_representative_point"
    access_status: str = "unknown"
    access_evidence: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    bounds: Optional[Tuple[float, float, float, float]] = None
    spatial_status: Optional[str] = None
    center_distance_km: Optional[float] = None
    bbox_min_distance_km: Optional[float] = None
    nearest_geometry_distance_km: Optional[float] = None
    distance_display: Optional[str] = None
    topographic_context: Optional[Dict[str, Any]] = None

    def __post_init__(self) -> None:
        if not self.source_url:
            self.source_url = f"https://www.openstreetmap.org/{self.osm_type}/{self.osm_id}"

    def format_distance_display(self, query_radius_km: Optional[float] = None) -> str:
        """Format an honest human-readable explanation of the distance measurement semantics."""
        rad_str = f"{query_radius_km:.2f} km" if query_radius_km is not None else "search radius"

        if self.distance_method == "uncertain_cache_reuse" or self.spatial_status == "UNCERTAIN_CACHE_REUSE":
            c_str = f"centroid {self.center_distance_km:.2f} km" if self.center_distance_km is not None else (f"centroid {self.distance_km:.2f} km" if self.distance_km is not None else "outside radius")
            b_str = f"bbox min ~{self.bbox_min_distance_km:.2f} km, " if self.bbox_min_distance_km is not None else ""
            return f"Uncertain inclusion ({b_str}{c_str}; requires fresh query)"

        if self.distance_method == "boundary_uncertain" or self.spatial_status == "BOUNDARY_UNCERTAIN":
            d_val = self.distance_km if self.distance_km is not None else 0.0
            return f"~{d_val:.2f} km (boundary threshold uncertainty \u00b115 m)"

        if self.distance_method == "exact_nearest_geometry" or (self.nearest_geometry_distance_km is not None):
            geom_d = self.nearest_geometry_distance_km if self.nearest_geometry_distance_km is not None else self.distance_km
            c_str = f"; centroid {self.center_distance_km:.2f} km" if self.center_distance_km is not None else ""
            return f"~{geom_d:.2f} km (nearest geometry{c_str})"

        if self.distance_method == "extended_geometry_bbox_lower_bound" or (
            self.spatial_status == "EXTENDED_GEOMETRY_INTERSECTING" and self.bbox_min_distance_km is not None
        ):
            c_str = f", centroid {self.center_distance_km:.2f} km" if self.center_distance_km is not None else ""
            return f"< {rad_str} (enters search area; bbox min ~{self.bbox_min_distance_km:.2f} km{c_str})"

        if self.distance_method == "extended_geometry_radius_bounded" or self.distance_method == "extended_geometry_upstream_confirmed" or (
            self.spatial_status == "EXTENDED_GEOMETRY_INTERSECTING"
        ):
            c_str = f"; centroid {self.center_distance_km:.2f} km" if self.center_distance_km is not None else ""
            return f"< {rad_str} (enters search area{c_str})"

        if self.geometry_type == "node_point":
            d_val = self.distance_km if self.distance_km is not None else 0.0
            return f"{d_val:.2f} km (exact node point)"

        if self.geometry_type in ("way_center", "relation_center"):
            d_val = self.distance_km if self.distance_km is not None else 0.0
            return f"{d_val:.2f} km (representative center point)"

        if self.distance_km is not None:
            return f"{self.distance_km:.2f} km straight-line"

        return "Unknown distance"

    def to_dict(self) -> Dict[str, Any]:
        """Convert Place instance to a serializable dictionary."""
        d = {
            "id": self.id,
            "osm_type": self.osm_type,
            "osm_id": self.osm_id,
            "name": self.name,
            "display_name": self.display_name,
            "terrain_category": self.terrain_category,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "tags": dict(self.tags),
            "source_url": self.source_url,
            "geometry_type": self.geometry_type,
            "retrieval_timestamp": self.retrieval_timestamp,
            "distance_km": round(self.distance_km, 3) if self.distance_km is not None else None,
            "distance_method": self.distance_method,
            "access_status": self.access_status,
            "access_evidence": self.access_evidence,
            "warnings": list(self.warnings),
        }
        if self.bounds is not None:
            d["bounds"] = self.bounds
        if self.spatial_status is not None:
            d["spatial_status"] = self.spatial_status
        if self.center_distance_km is not None:
            d["center_distance_km"] = round(self.center_distance_km, 3)
        if self.bbox_min_distance_km is not None:
            d["bbox_min_distance_km"] = round(self.bbox_min_distance_km, 3)
        if self.nearest_geometry_distance_km is not None:
            d["nearest_geometry_distance_km"] = round(self.nearest_geometry_distance_km, 3)
        if self.distance_display is not None:
            d["distance_display"] = self.distance_display
        if self.topographic_context is not None:
            d["topographic_context"] = self.topographic_context
        return d


@dataclass
class SearchResult:
    """Envelope containing search results and operational metadata.

    Attributes:
        places: List of matching normalized Place objects, sorted deterministically.
        total_found: Total candidate features identified before limit truncation.
        returned_count: Number of places returned in this result payload.
        query_center: Tuple of (latitude, longitude) for the search origin.
        radius_km: Search radius in kilometres applied during filtering.
        terrain_types: List of terrain categories searched.
        execution_time_ms: Total duration of the query and processing pipeline in milliseconds.
        status: Operation status ('success', 'empty', 'partial', 'error').
        warnings: Warnings encountered during discovery or processing.
        error_message: User-facing error message if status is 'error'.
    """

    places: List[Place]
    total_found: int
    returned_count: int
    query_center: Tuple[float, float]
    radius_km: float
    terrain_types: List[str]
    execution_time_ms: float
    status: str = "success"
    warnings: List[str] = field(default_factory=list)
    error_message: Optional[str] = None
    telemetry: Optional[Dict[str, Any]] = None
    deferred_places: List[Place] = field(default_factory=list)
    deferred_count: int = 0
    diversity_applied: bool = False
    diversity_deferred_by_group: Dict[str, int] = field(default_factory=dict)
    ineligible_places: List[Place] = field(default_factory=list)
    ineligible_count: int = 0
    uncertain_places: List[Place] = field(default_factory=list)
    uncertain_count: int = 0
    ranking_mode: str = "closest"
    funnel: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert SearchResult instance to a serializable dictionary."""
        d = {
            "status": self.status,
            "total_found": self.total_found,
            "returned_count": self.returned_count,
            "query_center": {"latitude": self.query_center[0], "longitude": self.query_center[1]},
            "radius_km": self.radius_km,
            "terrain_types": list(self.terrain_types),
            "execution_time_ms": round(self.execution_time_ms, 2),
            "places": [p.to_dict() for p in self.places],
            "warnings": list(self.warnings),
            "error_message": self.error_message,
            "telemetry": self.telemetry,
            "ranking_mode": self.ranking_mode,
        }
        if self.funnel is not None:
            d["funnel"] = self.funnel if isinstance(self.funnel, dict) else self.funnel.to_dict()
        if self.ineligible_count > 0:
            d["ineligible_count"] = self.ineligible_count
            d["ineligible_places"] = [p.to_dict() for p in self.ineligible_places]
        if self.uncertain_count > 0:
            d["uncertain_count"] = self.uncertain_count
            d["uncertain_places"] = [p.to_dict() for p in self.uncertain_places]
        if self.diversity_applied:
            d["diversity_applied"] = True
            d["deferred_count"] = self.deferred_count
            d["deferred_places"] = [p.to_dict() for p in self.deferred_places]
            d["diversity_deferred_by_group"] = dict(self.diversity_deferred_by_group)
        return d
