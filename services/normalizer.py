"""Normalization service for converting raw Overpass API elements into Place models.

This module sanitizes raw OpenStreetMap elements, extracts representative coordinates,
evaluates access evidence conservatively, transparently formats unnamed features,
and preserves source provenance.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from config.terrain_tags import (
    TERRAIN_REGISTRY,
    get_terrain_definition,
    infer_terrains_from_tags,
)
from models.place import Place
from services.distance import validate_coordinates

logger = logging.getLogger(__name__)

ACCESS_WARNING_DISCLAIMER: str = (
    "OpenStreetMap tag data does not guarantee legal right of way, visitor access, or safe conditions."
)


def extract_representative_coordinates(
    element: Dict[str, Any]
) -> Tuple[Optional[float], Optional[float], str]:
    """Extract representative latitude and longitude from an OSM element.

    For nodes, direct 'lat' and 'lon' fields are used.
    For ways and relations, the 'center' sub-object returned by Overpass 'out center' is used.

    Returns:
        Tuple of (latitude, longitude, geometry_type).
        Coordinates are (None, None) if missing or invalid.
    """
    elem_type = element.get("type", "").lower()

    if elem_type == "node":
        lat = element.get("lat")
        lon = element.get("lon")
        if lat is not None and lon is not None:
            try:
                f_lat = float(lat)
                f_lon = float(lon)
                validate_coordinates(f_lat, f_lon)
                return f_lat, f_lon, "node_point"
            except (ValueError, TypeError):
                return None, None, "invalid"

    elif elem_type in ("way", "relation"):
        center = element.get("center")
        if isinstance(center, dict):
            lat = center.get("lat")
            lon = center.get("lon")
            if lat is not None and lon is not None:
                try:
                    f_lat = float(lat)
                    f_lon = float(lon)
                    validate_coordinates(f_lat, f_lon)
                    return f_lat, f_lon, f"{elem_type}_center"
                except (ValueError, TypeError):
                    return None, None, "invalid"

    return None, None, "missing"


def evaluate_access(tags: Dict[str, str]) -> Tuple[str, str]:
    """Evaluate access status and supporting evidence from OSM tags.

    We adopt a strictly honest, conservative approach:
    We never assume public access without explicit positive tagging, and we explicitly
    document that OSM tags do not guarantee legal right of way.

    Returns:
        Tuple of (access_status, access_evidence).
        access_status is one of: 'public', 'permissive', 'restricted', 'unknown'.
    """
    access = tags.get("access", "").lower()
    foot = tags.get("foot", "").lower()

    # Explicit restrictions
    if access in ("no", "private") or foot in ("no", "private"):
        active_tag = f"access={access}" if access in ("no", "private") else f"foot={foot}"
        return "restricted", f"Explicit restriction in OSM ({active_tag})"

    # Permissive access (tolerated by owner, revocable)
    if access == "permissive" or foot == "permissive":
        return "permissive", "Tagged 'permissive' in OSM (owner permission granted, may be revocable)"

    # Explicit positive access
    if access in ("yes", "public") or foot in ("yes", "public", "designated"):
        active_tag = f"access={access}" if access in ("yes", "public") else f"foot={foot}"
        return "public", f"Explicit public access tagged in OSM ({active_tag})"

    # Unknown fallback
    return "unknown", "No explicit access tags in OSM; legal access and entry conditions unverified"


def resolve_terrain_category(
    tags: Dict[str, str], requested_terrains: Optional[Sequence[str]] = None
) -> str:
    """Determine the canonical terrain category for an element.

    Prioritizes requested terrain categories first to maintain search context.
    Falls back to any registered category that matches, or 'unknown'.
    """
    if requested_terrains:
        for t_id in requested_terrains:
            definition = get_terrain_definition(t_id)
            if definition and definition.matches(tags):
                return t_id

    inferred = infer_terrains_from_tags(tags)
    if inferred:
        return inferred[0]

    return "unclassified"


def format_display_name(
    name: Optional[str],
    terrain_category: str,
    elem_type: str,
    tags: Optional[Dict[str, str]] = None,
) -> str:
    """Format a truthful, descriptive display name for the place.

    If name is absent, transparently labels as 'Unnamed <Terrain>' rather
    than inventing a fictitious name. If tags indicate general untyped water,
    honestly formats as 'Unnamed Water Body'.
    """
    if name and name.strip():
        return name.strip()

    if tags and tags.get("natural") == "water" and not tags.get("water"):
        return "Unnamed Water Body"

    definition = get_terrain_definition(terrain_category)
    if definition:
        return f"Unnamed {definition.singular_name}"

    return f"Unnamed {elem_type.capitalize()} Feature"


def normalize_element(
    element: Dict[str, Any],
    requested_terrains: Optional[Sequence[str]] = None,
    retrieval_timestamp: Optional[str] = None,
) -> Tuple[Optional[Place], Optional[str]]:
    """Normalize a single raw Overpass element into a Place dataclass.

    Args:
        element: Raw dictionary from Overpass 'elements' list.
        requested_terrains: Optional list of terrain categories in the active query.
        retrieval_timestamp: Optional ISO 8601 retrieval timestamp.

    Returns:
        Tuple of (Place or None, warning or None).
    """
    if not isinstance(element, dict):
        return None, "Skipped malformed element: element is not a dictionary."

    elem_type = str(element.get("type", "")).lower()
    elem_id = element.get("id")

    if elem_type not in ("node", "way", "relation") or elem_id is None:
        return None, f"Skipped malformed element: invalid type '{elem_type}' or missing id."

    try:
        osm_id = int(elem_id)
    except (ValueError, TypeError):
        return None, f"Skipped element with non-integer id: {elem_id}"

    # Extract coordinates
    lat, lon, geom_type = extract_representative_coordinates(element)
    if lat is None or lon is None:
        return None, f"Skipped {elem_type}/{osm_id}: missing or invalid representative coordinates."

    raw_tags = element.get("tags") or {}
    tags: Dict[str, str] = {str(k): str(v) for k, v in raw_tags.items()}

    # Name extraction (prefer primary 'name', fallback to specific multilingual or alternate tags)
    raw_name = (
        tags.get("name")
        or tags.get("name:en")
        or tags.get("name:hi")
        or tags.get("name:pa")
        or tags.get("int_name")
        or tags.get("alt_name")
    )
    name = raw_name.strip() if raw_name and raw_name.strip() else None

    # Extract bounding box if available
    raw_bounds = element.get("bounds")
    bounds = None
    if isinstance(raw_bounds, dict):
        try:
            bounds = (
                float(raw_bounds["minlat"]),
                float(raw_bounds["minlon"]),
                float(raw_bounds["maxlat"]),
                float(raw_bounds["maxlon"]),
            )
        except (KeyError, TypeError, ValueError):
            bounds = None
    elif isinstance(raw_bounds, (list, tuple)) and len(raw_bounds) == 4:
        try:
            bounds = (float(raw_bounds[0]), float(raw_bounds[1]), float(raw_bounds[2]), float(raw_bounds[3]))
        except (TypeError, ValueError):
            bounds = None

    # Terrain classification
    terrain_cat = resolve_terrain_category(tags, requested_terrains)
    display_name = format_display_name(name, terrain_cat, elem_type, tags=tags)

    # Access evaluation
    access_status, access_evidence = evaluate_access(tags)

    # Warnings and provenance notes
    warnings: List[str] = [ACCESS_WARNING_DISCLAIMER]
    if geom_type in ("way_center", "relation_center"):
        warnings.append(
            "Representative coordinate (center point); feature physical boundary may extend beyond this point."
        )

    ts = retrieval_timestamp or datetime.now(timezone.utc).isoformat()
    stable_id = f"{elem_type}/{osm_id}"

    place = Place(
        id=stable_id,
        osm_type=elem_type,
        osm_id=osm_id,
        name=name,
        display_name=display_name,
        terrain_category=terrain_cat,
        latitude=lat,
        longitude=lon,
        tags=tags,
        source_url=f"https://www.openstreetmap.org/{elem_type}/{osm_id}",
        geometry_type=geom_type,
        retrieval_timestamp=ts,
        distance_km=None,
        distance_method="haversine_representative_point",
        access_status=access_status,
        access_evidence=access_evidence,
        warnings=warnings,
        bounds=bounds,
    )

    return place, None


def normalize_elements(
    elements: Sequence[Dict[str, Any]],
    requested_terrains: Optional[Sequence[str]] = None,
    retrieval_timestamp: Optional[str] = None,
) -> Tuple[List[Place], List[str]]:
    """Normalize a collection of Overpass elements into Place objects.

    Args:
        elements: Sequence of raw Overpass element dictionaries.
        requested_terrains: Optional sequence of terrain categories in the query.
        retrieval_timestamp: Optional ISO 8601 timestamp.

    Returns:
        Tuple of (list of valid Place objects, list of processing warnings).
    """
    places: List[Place] = []
    warnings: List[str] = []

    ts = retrieval_timestamp or datetime.now(timezone.utc).isoformat()

    for elem in elements:
        place, warning = normalize_element(elem, requested_terrains, ts)
        if warning:
            warnings.append(warning)
        if place:
            places.append(place)

    return places, warnings
