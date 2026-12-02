"""Terrain configuration and OpenStreetMap tag mapping registry for Nature Explorer.

This module defines the mapping between user-facing terrain categories
(e.g., rivers, lakes, forests, hills) and OpenStreetMap (OSM) tag predicates.

Key Design Principles:
1. Explicit Predicate Logic: A terrain category consists of one or more alternative
   tag clauses (OR). Each clause contains one or more required key-value pairs (AND).
   This avoids conflating independent conditions.
2. Extensibility: New terrain categories can be registered dynamically or declared
   in the static registry without modifying search engine logic.
3. OSM Mapping Limitations:
   - Incomplete water tagging: In OSM, many water bodies carry `natural=water`
     without a specific `water=lake` or `water=pond` sub-tag. We include explicit
     lake/pond sub-tags as well as common fallbacks where appropriate.
   - Ambiguous vegetation: `natural=wood` represents ancient/semi-natural woodland,
     whereas `landuse=forest` frequently indicates managed forestry, but both are
     experienced as forested terrain.
   - Geometry considerations: Linear waterways (rivers, streams) are primarily ways,
     while peaks are predominantly nodes, and lakes/forests are ways or multipolygon relations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple


@dataclass(frozen=True)
class TagClause:
    """Represents a conjunction (AND) of required OSM tag key-value pairs.

    All tags in `required_tags` must match for this clause to evaluate to True.
    If `exclude_tags` is provided, none of the forbidden tag pairs may match.
    """

    required_tags: Dict[str, str]
    exclude_tags: Dict[str, Any] = field(default_factory=dict)

    def matches(self, tags: Dict[str, str]) -> bool:
        """Check if the provided OSM tags satisfy this clause."""
        # All required tags must match exactly
        for k, v in self.required_tags.items():
            if tags.get(k) != v:
                return False
        # No excluded tags may match
        for k, v in self.exclude_tags.items():
            actual = tags.get(k)
            if actual is not None:
                if isinstance(v, (list, tuple, set)):
                    if actual in v:
                        return False
                elif actual == v:
                    return False
        return True

    def to_overpass_selector(self) -> str:
        """Convert this clause to an Overpass QL tag filter snippet.

        Example:
            required_tags={'natural': 'water', 'water': 'lake'}
            -> '["natural"="water"]["water"="lake"]'
        """
        selectors: List[str] = []
        for k, v in self.required_tags.items():
            selectors.append(f'["{k}"="{v}"]')
        for k, v in self.exclude_tags.items():
            if isinstance(v, (list, tuple, set)):
                for val in v:
                    selectors.append(f'["{k}"!="{val}"]')
            else:
                selectors.append(f'["{k}"!="{v}"]')
        return "".join(selectors)


@dataclass(frozen=True)
class TerrainDefinition:
    """Defines a user-facing terrain type and its underlying OSM matching predicates.

    Attributes:
        id: Unique machine-readable identifier (e.g., 'rivers', 'lakes').
        display_name: Human-readable name (plural / collective).
        singular_name: Human-readable singular name for individual features.
        description: Brief description of the terrain feature and mapping nuance.
        clauses: List of alternative TagClauses (OR logic across clauses).
        element_types: Tuple of valid OSM element types ('node', 'way', 'relation').
        icon: Semantic icon or marker hint for UI rendering.
    """

    id: str
    display_name: str
    singular_name: str
    description: str
    clauses: Tuple[TagClause, ...]
    element_types: Tuple[str, ...] = ("node", "way", "relation")
    icon: str = "map-pin"

    def matches(self, tags: Dict[str, str]) -> bool:
        """Check if any clause matches the provided tags (OR across clauses)."""
        return any(clause.matches(tags) for clause in self.clauses)


# Static registry of supported terrain types
TERRAIN_REGISTRY: Dict[str, TerrainDefinition] = {
    "rivers": TerrainDefinition(
        id="rivers",
        display_name="Rivers",
        singular_name="River",
        description="Major natural watercourses carrying freshwater to oceans, lakes, or larger rivers.",
        clauses=(
            TagClause(required_tags={"waterway": "river"}),
        ),
        element_types=("way", "relation"),
        icon="water",
    ),
    "streams": TerrainDefinition(
        id="streams",
        display_name="Streams & Brooks",
        singular_name="Stream",
        description="Narrow, shallow waterways including creeks, brooks, and seasonal rivulets.",
        clauses=(
            TagClause(required_tags={"waterway": "stream"}),
            TagClause(required_tags={"waterway": "brook"}),
        ),
        element_types=("way",),
        icon="waves",
    ),
    "lakes": TerrainDefinition(
        id="lakes",
        display_name="Lakes & Reservoirs",
        singular_name="Lake",
        description="Large inland bodies of standing water, including natural lakes and major reservoirs.",
        clauses=(
            TagClause(required_tags={"natural": "water", "water": "lake"}),
            TagClause(required_tags={"water": "lake"}),
            TagClause(required_tags={"natural": "water", "water": "reservoir"}),
            TagClause(required_tags={"landuse": "reservoir"}),
            TagClause(
                required_tags={"natural": "water"},
                exclude_tags={"water": ("pond", "wastewater"), "waterway": ("drain", "ditch")},
            ),
        ),
        element_types=("way", "relation"),
        icon="droplets",
    ),
    "ponds": TerrainDefinition(
        id="ponds",
        display_name="Ponds",
        singular_name="Pond",
        description="Small standing freshwater bodies, natural or artificial (village ponds, retention ponds).",
        clauses=(
            TagClause(required_tags={"natural": "water", "water": "pond"}),
            TagClause(required_tags={"water": "pond"}),
        ),
        element_types=("way", "relation"),
        icon="droplet",
    ),
    "waterfalls": TerrainDefinition(
        id="waterfalls",
        display_name="Waterfalls",
        singular_name="Waterfall",
        description="Steep or vertical descents of water in a stream or river course.",
        clauses=(
            TagClause(required_tags={"waterway": "waterfall"}),
            TagClause(required_tags={"natural": "waterfall"}),
        ),
        element_types=("node", "way"),
        icon="compass",
    ),
    "hills_peaks": TerrainDefinition(
        id="hills_peaks",
        display_name="Hills & Peaks",
        singular_name="Peak / Hill",
        description="Elevated topographic features including mountain summits, hilltops, and prominent ridges.",
        clauses=(
            TagClause(required_tags={"natural": "peak"}),
            TagClause(required_tags={"natural": "hill"}),
            TagClause(required_tags={"natural": "ridge"}),
            TagClause(required_tags={"natural": "cliff"}),
            TagClause(required_tags={"natural": "volcano"}),
            TagClause(required_tags={"mountain_pass": "yes"}),
        ),
        element_types=("node", "way"),
        icon="mountain",
    ),
    "forests": TerrainDefinition(
        id="forests",
        display_name="Forests & Woodlands",
        singular_name="Forest",
        description="Wooded lands, natural woodlands, and designated forest reserves.",
        clauses=(
            TagClause(required_tags={"natural": "wood"}),
            TagClause(required_tags={"landuse": "forest"}),
        ),
        element_types=("way", "relation"),
        icon="tree-pine",
    ),
    "beaches": TerrainDefinition(
        id="beaches",
        display_name="Beaches & Riverbanks",
        singular_name="Beach",
        description="Sandy or shingle shorelines along lakes, rivers, or seas.",
        clauses=(
            TagClause(required_tags={"natural": "beach"}),
        ),
        element_types=("way", "relation", "node"),
        icon="umbrella",
    ),
    "springs": TerrainDefinition(
        id="springs",
        display_name="Freshwater Springs",
        singular_name="Spring",
        description="Natural freshwater springs, mountain springs, and mineral sources issuing from aquifers.",
        clauses=(
            TagClause(required_tags={"natural": "spring"}),
        ),
        element_types=("node", "way"),
        icon="droplets",
    ),
}


def get_terrain_definition(terrain_id: str) -> Optional[TerrainDefinition]:
    """Retrieve a terrain definition by ID, or None if unrecognized."""
    return TERRAIN_REGISTRY.get(terrain_id.strip().lower())


def list_available_terrains() -> List[TerrainDefinition]:
    """Return all currently registered terrain definitions."""
    return list(TERRAIN_REGISTRY.values())


def validate_terrain_ids(terrain_ids: Sequence[str]) -> List[str]:
    """Validate a sequence of terrain category IDs.

    Args:
        terrain_ids: Sequence of candidate terrain IDs.

    Returns:
        List of sanitized, valid terrain IDs.

    Raises:
        ValueError: If terrain_ids is empty or contains unknown identifiers.
    """
    if not terrain_ids:
        raise ValueError("At least one terrain type must be selected.")

    valid: List[str] = []
    unknown: List[str] = []

    for raw_id in terrain_ids:
        sanitized = raw_id.strip().lower()
        if sanitized in TERRAIN_REGISTRY:
            if sanitized not in valid:
                valid.append(sanitized)
        else:
            unknown.append(raw_id)

    if unknown:
        raise ValueError(
            f"Unknown terrain type(s): {', '.join(unknown)}. "
            f"Valid options are: {', '.join(TERRAIN_REGISTRY.keys())}"
        )

    return valid


def match_tags_to_terrain(tags: Dict[str, str], terrain_id: str) -> bool:
    """Check whether a dictionary of OSM tags matches the specified terrain definition."""
    definition = get_terrain_definition(terrain_id)
    if not definition:
        return False
    return definition.matches(tags)


def infer_terrains_from_tags(tags: Dict[str, str]) -> List[str]:
    """Infer which registered terrain categories match a given set of OSM tags.

    Returns:
        List of matched terrain IDs. May return multiple if tags overlap.
    """
    matched: List[str] = []
    for t_id, definition in TERRAIN_REGISTRY.items():
        if definition.matches(tags):
            matched.append(t_id)
    return matched
