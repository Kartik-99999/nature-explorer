"""Presentation diversity service for Nature Explorer.

This module provides a pure, deterministic, non-identity re-ranking function
that reduces repetitive representation of adjacent or contiguous linear/area features
(such as multiple segments of a single river or parcels of a single woodland)
in primary search results without altering underlying OSM entity identity.

SAFETY & DESIGN INVARIANTS:
1. Non-Identity Semantics: Grouping for presentation diversity does NOT assert
   or establish that two OSM elements are the same physical real-world entity.
2. Zero Object Mutation: Input Place objects, their tags, coordinates, and distances
   are never modified, merged, or combined.
3. Complete Candidate Preservation: All original candidates remain accessible in
   the deferred collection, guaranteeing zero data loss.
4. Deterministic Stability: Preserves original input order as tie-breaker.
5. Local Spatial Bounding: Unnamed or generic features are grouped only within
   bounded local spatial cells (e.g. 3 km) to prevent distant unnamed features
   from starving each other.
"""

from __future__ import annotations

import collections
from dataclasses import dataclass, field
import math
import re
from typing import Dict, List, Optional, Sequence, Set, Tuple

from models.place import Place

# Topographic vernacular and generic terms that do not constitute unique identities
GENERIC_TERMS: Set[str] = {
    "nullah", "nallah", "nala", "choe", "cho", "khadd", "khad",
    "canal", "drain", "ditch", "channel", "branch", "distributary",
    "stream", "river", "waterway", "water", "brook", "creek",
    "pond", "lake", "talai", "jheel", "talaab", "sarovar", "reservoir",
    "forest", "wood", "jungle", "reserved forest", "sanctuary",
    "unnamed", "unknown", "nature", "green area",
}


def is_generic_name(name: Optional[str]) -> bool:
    """Determine whether a feature name consists solely of generic or vernacular terms."""
    if not name:
        return True
    cleaned = re.sub(r"[^\w\s]", " ", name).strip().lower()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned or cleaned in GENERIC_TERMS:
        return True
    if cleaned.startswith("unnamed") or cleaned.startswith("unknown"):
        return True
    # Numbered or indexed generic terms e.g. "drain 8", "drain no 8", "nullah 3", "culvert 2"
    words = cleaned.split()
    if words and words[0] in ("drain", "nullah", "nallah", "nala", "choe", "cho", "khadd", "khad", "ditch", "culvert", "siphon"):
        remainder = " ".join(words[1:])
        if not remainder or re.match(r"^(no|num|number)?\s*\d+[a-z]?$", remainder):
            return True
    return False


def get_spatial_cell_id(lat: float, lon: float, cell_size_km: float) -> str:
    """Map decimal coordinates to a deterministic 2D spatial grid cell."""
    if cell_size_km <= 0:
        return "cell_0_0"
    lat_deg_per_km = 1.0 / 111.0
    cos_lat = max(0.01, math.cos(math.radians(lat)))
    lon_deg_per_km = 1.0 / (111.0 * cos_lat)

    delta_lat = cell_size_km * lat_deg_per_km
    delta_lon = cell_size_km * lon_deg_per_km

    cell_x = int(math.floor(lat / delta_lat))
    cell_y = int(math.floor(lon / delta_lon))
    return f"cell_{cell_x}_{cell_y}"


def build_diversity_group_key(
    place: Place,
    local_cell_size_km: float = 3.0,
    named_cell_size_km: float = 15.0,
) -> Tuple[str, str]:
    """Construct a conservative presentation diversity key.

    Returns:
        (group_type, group_key) where group_type is 'named' or 'generic'.
    """
    cat = place.terrain_category or "unknown"
    name = place.name.strip().lower() if place.name else None

    if name and not is_generic_name(name):
        # Named features: use regional spatial cell to isolate distant identical names
        cell_id = get_spatial_cell_id(place.latitude, place.longitude, named_cell_size_km)
        return ("named", f"{cat}:{name}:{cell_id}")
    else:
        # Generic or unnamed features: strictly bounded by local spatial cell
        cell_id = get_spatial_cell_id(place.latitude, place.longitude, local_cell_size_km)
        return ("generic", f"{cat}:__generic__:{cell_id}")


@dataclass(frozen=True)
class DiversityResult:
    """Envelope containing diversity-adjusted presentation and preserved candidates."""

    primary_places: List[Place]
    deferred_places: List[Place]
    deferred_counts_by_group: Dict[str, int] = field(default_factory=dict)
    total_candidates: int = 0
    primary_count: int = 0
    deferred_count: int = 0


def apply_presentation_diversity(
    places: Sequence[Place],
    limit: int = 50,
    max_per_name: int = 1,
    max_per_local_group: int = 2,
    local_cell_size_km: float = 3.0,
    named_cell_size_km: float = 15.0,
    preserve_input_order: bool = False,
) -> DiversityResult:
    """Select a diverse primary presentation list while preserving all deferred candidates.

    Args:
        places: Deterministically sorted candidates (by distance, category, osm_id).
        limit: Maximum number of places to display in the primary result list.
        max_per_name: Maximum repetitions of a distinct named feature in the primary list.
        max_per_local_group: Maximum generic/unnamed items per local spatial cell.
        local_cell_size_km: Spatial cell size for local generic grouping.
        named_cell_size_km: Spatial cell size for named feature grouping.
        preserve_input_order: If True, candidate selection preserves the caller's input sequence
            (e.g., relevance-ranked order) instead of sorting by distance.

    Returns:
        DiversityResult containing primary_places and deferred_places.
    """
    total_candidates = len(places)
    if total_candidates == 0 or limit <= 0:
        return DiversityResult(
            primary_places=[],
            deferred_places=list(places),
            deferred_counts_by_group={},
            total_candidates=total_candidates,
            primary_count=0,
            deferred_count=total_candidates,
        )

    primary_candidates: List[Place] = []
    deferred_candidates: List[Place] = []
    group_counts: collections.Counter[str] = collections.Counter()
    deferred_counts_by_group: collections.Counter[str] = collections.Counter()

    if preserve_input_order:
        sorted_places = list(places)
    else:
        # Canonical deterministic pre-sorting to guarantee input-order stability
        sorted_places = sorted(
            places,
            key=lambda p: (
                p.distance_km if p.distance_km is not None else float("inf"),
                p.terrain_category or "",
                p.osm_type or "",
                p.osm_id,
            ),
        )

    for place in sorted_places:
        group_type, group_key = build_diversity_group_key(
            place,
            local_cell_size_km=local_cell_size_km,
            named_cell_size_km=named_cell_size_km,
        )
        max_quota = max_per_name if group_type == "named" else max_per_local_group

        if group_counts[group_key] < max_quota:
            primary_candidates.append(place)
            group_counts[group_key] += 1
        else:
            deferred_candidates.append(place)
            deferred_counts_by_group[group_key] += 1

    # Slice primary results to desired limit
    final_primary = primary_candidates[:limit]
    # Any primary candidates exceeding the limit fall back to the deferred collection
    excess_primary = primary_candidates[limit:]

    final_deferred = deferred_candidates + excess_primary
    # Preserve deterministic distance ordering for deferred inspection
    final_deferred.sort(
        key=lambda p: (
            p.distance_km if p.distance_km is not None else float("inf"),
            p.terrain_category,
            p.osm_type,
            p.osm_id,
        )
    )

    return DiversityResult(
        primary_places=final_primary,
        deferred_places=final_deferred,
        deferred_counts_by_group=dict(deferred_counts_by_group),
        total_candidates=total_candidates,
        primary_count=len(final_primary),
        deferred_count=len(final_deferred),
    )
