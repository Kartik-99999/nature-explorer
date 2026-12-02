"""Deduplication service for OpenStreetMap place entities.

This module removes duplicate features returned by overlapping query clauses
or recursive relations while strictly preserving distinct physical features
that share identical names or tags.

DEDUPLICATION PRINCIPLES:
1. Primary Identity is (osm_type, osm_id):
   In OpenStreetMap, the unique identity of any entity is the tuple of its type
   ('node', 'way', 'relation') and its numeric ID. This is globally unique within OSM.
2. Names are Non-Unique:
   Multiple distinct rivers, hills, or village ponds frequently share identical names
   (e.g., 'Ghaggar River', 'Shivalik Hills', or unnamed features). We NEVER merge
   distinct OSM objects merely because they have identical names.
3. OSM Segmented Ways:
   A long river or large forest is often split by OSM contributors into multiple
   way segments (e.g., at bridges, administrative borders, or section splits).
   Each segment carries its own OSM ID and representative point. We do not perform
   heuristic name-based merging because doing so without geometric topological stitching
   risks conflating distant, unrelated watercourses or deleting valid local access points.
"""

from __future__ import annotations

import logging
from typing import List, Set, Tuple

from models.place import Place

logger = logging.getLogger(__name__)


def deduplicate_places(places: List[Place]) -> Tuple[List[Place], int]:
    """Remove duplicate Place objects based on their stable (osm_type, osm_id) identity.

    Preserves the first occurrence in the list to maintain query-priority ordering.

    Args:
        places: List of Place objects that may contain duplicate OSM entities.

    Returns:
        Tuple of (deduplicated list of Place objects, count of duplicates removed).
    """
    seen_ids: Set[str] = set()
    deduped: List[Place] = []
    duplicates_count = 0

    for place in places:
        # Use stable unique identifier: e.g., 'node/12345'
        if place.id in seen_ids:
            duplicates_count += 1
            logger.debug("Duplicate OSM entity skipped: %s (%s)", place.id, place.display_name)
            continue

        seen_ids.add(place.id)
        deduped.append(place)

    return deduped, duplicates_count
