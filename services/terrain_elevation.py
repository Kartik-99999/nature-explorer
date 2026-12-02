"""Topographic Elevation Context & Relative Relief Research Prototype for Nature Explorer.

This module investigates offline elevation intelligence for hills, peaks, ridges,
viewpoints, and mountain terrain in Nature Explorer.

Capabilities:
1. Robust elevation parsing and unit normalization (metres, feet conversions, range validation).
2. Neighborhood relative relief and dominance calculation among geographic summits.
3. Topographic classification (Major Summit, Prominent Peak, Foothill Summit, Ridge, Low Hill).
4. Viewpoint & panoramic potential indicator mining.
5. Strict safety disclaimers (elevation does not prove safe access, trail existence, or legal right of way).
6. Auditable presentation formatting for user-facing place cards without misleading prominence claims.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.geo_accuracy import calculate_haversine_distance_m

logger = logging.getLogger(__name__)

# Valid terrestrial elevation bounds on Earth (metres)
MIN_TERRESTRIAL_ELEVATION_M: float = -430.0  # Dead Sea shore
MAX_TERRESTRIAL_ELEVATION_M: float = 8849.0  # Mount Everest summit

# Prominence classification thresholds (metres)
MAJOR_SUMMIT_MIN_ELEVATION_M: float = 2000.0
PROMINENT_PEAK_MIN_ELEVATION_M: float = 1400.0
FOOTHILL_SUMMIT_MIN_ELEVATION_M: float = 700.0


class TopographicCategory(str, Enum):
    """Topographic classification based on elevation, relief, and feature characteristics."""

    MAJOR_SUMMIT = "MAJOR_SUMMIT"
    """High-elevation mountain summit exceeding 2,000m (e.g. Karol Tibba, Kali Tibba)."""

    PROMINENT_PEAK = "PROMINENT_PEAK"
    """Significant regional mountain peak exceeding 1,400m (e.g. Kasauli Peak, Barog Peak)."""

    FOOTHILL_SUMMIT = "FOOTHILL_SUMMIT"
    """Elevated foothill summit between 700m and 1,400m (e.g. Shivalik ridge summits)."""

    RIDGE_OR_CLIFF = "RIDGE_OR_CLIFF"
    """Linear elevated ridge, cliff face, or escarpment."""

    LOW_HILL_OR_KNOLL = "LOW_HILL_OR_KNOLL"
    """Low-elevation hill or knoll below 700m."""

    UNCLASSIFIED_ELEVATION = "UNCLASSIFIED_ELEVATION"
    """Topographic feature with unverified or missing elevation data."""


@dataclass(frozen=True)
class TopographicContext:
    """Auditable topographic and elevation profile for a geographic feature.

    Attributes:
        elevation_m: Verified elevation in metres above mean sea level, or None if unknown.
        elevation_source: Source provenance ('tag_verified_metres', 'tag_converted_feet', 'unknown').
        topographic_category: Classification of topographic scale.
        relative_dominance_m: Vertical difference in metres above the median neighboring summit (if known).
        is_viewpoint_indicated: True if tags indicate scenic panoramic viewpoint or lookout.
        safety_advisory: Explicit safety warning regarding mountain hazards and unverified paths.
        local_relief_ranking: Ordinal ranking among neighboring peaks within the search radius (1 = highest).
    """

    elevation_m: Optional[float]
    elevation_source: str
    topographic_category: TopographicCategory
    relative_dominance_m: Optional[float] = None
    is_viewpoint_indicated: bool = False
    safety_advisory: str = (
        "High elevation and steep terrain involve significant exposure and hazards. "
        "OpenStreetMap topographic tags do not guarantee safe trails, marked routes, or legal entry."
    )
    local_relief_ranking: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "elevation_m": self.elevation_m,
            "elevation_source": self.elevation_source,
            "topographic_category": self.topographic_category.value,
            "relative_dominance_m": (
                round(self.relative_dominance_m, 1)
                if self.relative_dominance_m is not None
                else None
            ),
            "is_viewpoint_indicated": self.is_viewpoint_indicated,
            "safety_advisory": self.safety_advisory,
            "local_relief_ranking": self.local_relief_ranking,
        }


@dataclass(frozen=True)
class TopographicPresentation:
    """Formatted user-facing presentation data for place card elevation and viewpoint badges.

    Attributes:
        should_render: True if place has elevation, is a viewpoint, or belongs to hills_peaks.
        elevation_display: Human-readable elevation string (e.g. '2,248 m (OSM verified)').
        elevation_provenance: Provenance description ('OSM tag verified metres', 'Converted from imperial units', etc.).
        category_badge: Human-readable scale label (e.g. '🏔️ Major Mountain Summit (>2,000m)').
        local_rank_display: Accurate label for ordinal elevation rank (e.g. 'Local Elevation Rank: #1 in search area').
            (NOTE: Strictly not labeled 'Prominence' to adhere to geographic accuracy standards).
        relative_relief_display: Accurate label for height above neighbor median (e.g. '+340 m above local median summit').
        viewpoint_badge: '🌅 Scenic Viewpoint / Lookout' or None.
        viewpoint_evidence: Explanation of why viewpoint was recognized.
        safety_advisory: Mandatory mountain terrain safety disclaimer.
        context: The underlying TopographicContext dataclass.
    """

    should_render: bool
    elevation_display: Optional[str]
    elevation_provenance: str
    category_badge: Optional[str]
    local_rank_display: Optional[str]
    relative_relief_display: Optional[str]
    viewpoint_badge: Optional[str]
    viewpoint_evidence: Optional[str]
    safety_advisory: str
    context: TopographicContext

    def to_dict(self) -> Dict[str, Any]:
        return {
            "should_render": self.should_render,
            "elevation_display": self.elevation_display,
            "elevation_provenance": self.elevation_provenance,
            "category_badge": self.category_badge,
            "local_rank_display": self.local_rank_display,
            "relative_relief_display": self.relative_relief_display,
            "viewpoint_badge": self.viewpoint_badge,
            "viewpoint_evidence": self.viewpoint_evidence,
            "safety_advisory": self.safety_advisory,
            "context": self.context.to_dict(),
        }


def parse_elevation_from_tags(tags: Dict[str, str]) -> Tuple[Optional[float], str]:
    """Parse and normalize elevation in metres from OSM tags.

    Handles:
    - Pure numbers: "1908", "2248.5"
    - Metric suffix: "1872 m", "1872m", "1872 meters"
    - Imperial units: "6260 ft", "6260'", "6260 feet" -> converted to metres
    - Malformed or out-of-bounds strings -> (None, 'unknown')

    Returns:
        Tuple of (elevation_in_metres, elevation_source).
    """
    raw_ele = tags.get("ele") or tags.get("elevation") or tags.get("alt")
    if not raw_ele:
        return None, "unknown"

    cleaned = str(raw_ele).strip().lower()

    # Case A: Imperial feet (e.g. "6260 ft", "6260 feet", "6260'")
    feet_match = re.search(r"^([+-]?\d+(?:\.\d+)?)\s*(?:ft|feet|')$", cleaned)
    if feet_match:
        try:
            val_feet = float(feet_match.group(1))
            val_m = val_feet * 0.3048
            if MIN_TERRESTRIAL_ELEVATION_M <= val_m <= MAX_TERRESTRIAL_ELEVATION_M:
                return round(val_m, 1), "tag_converted_feet"
        except (ValueError, TypeError):
            pass

    # Case B: Metric metres (e.g. "1908", "1908 m", "1908m", "1908 metres")
    metric_match = re.search(r"^([+-]?\d+(?:\.\d+)?)\s*(?:m|metres|meters)?$", cleaned)
    if metric_match:
        try:
            val_m = float(metric_match.group(1))
            if MIN_TERRESTRIAL_ELEVATION_M <= val_m <= MAX_TERRESTRIAL_ELEVATION_M:
                return round(val_m, 1), "tag_verified_metres"
        except (ValueError, TypeError):
            pass

    return None, "unknown"


def evaluate_viewpoint_potential(tags: Dict[str, str]) -> bool:
    """Check if OSM tags indicate panoramic viewpoints, lookouts, or viewing platforms."""
    if tags.get("tourism") == "viewpoint":
        return True
    if tags.get("viewpoint") in ("yes", "panoramic"):
        return True

    name = str(tags.get("name") or "").lower()
    description = str(tags.get("description") or "").lower()
    keywords = ("sunset point", "sunrise point", "lookout", "view point", "viewpoint", "monkey point", "panoramic")
    return any(kw in name or kw in description for kw in keywords)


def classify_topographic_feature(
    elevation_m: Optional[float], tags: Dict[str, str]
) -> TopographicCategory:
    """Determine the topographic category using elevation and structural tags."""
    natural = str(tags.get("natural", "")).lower()

    if natural in ("ridge", "cliff", "arete"):
        return TopographicCategory.RIDGE_OR_CLIFF

    if elevation_m is None:
        return TopographicCategory.UNCLASSIFIED_ELEVATION

    if elevation_m >= MAJOR_SUMMIT_MIN_ELEVATION_M:
        return TopographicCategory.MAJOR_SUMMIT
    elif elevation_m >= PROMINENT_PEAK_MIN_ELEVATION_M:
        return TopographicCategory.PROMINENT_PEAK
    elif elevation_m >= FOOTHILL_SUMMIT_MIN_ELEVATION_M:
        return TopographicCategory.FOOTHILL_SUMMIT
    else:
        return TopographicCategory.LOW_HILL_OR_KNOLL


def compute_topographic_context(
    feature_lat: float,
    feature_lon: float,
    tags: Dict[str, str],
    neighboring_elevations: Optional[Sequence[float]] = None,
) -> TopographicContext:
    """Compute complete topographic context profile for a single natural feature."""
    ele_m, source = parse_elevation_from_tags(tags)
    is_viewpoint = evaluate_viewpoint_potential(tags)
    category = classify_topographic_feature(ele_m, tags)

    relative_dominance: Optional[float] = None
    ranking: Optional[int] = None

    if ele_m is not None and neighboring_elevations:
        valid_neighbors = [e for e in neighboring_elevations if e is not None]
        if valid_neighbors:
            # Ordinal rank: 1 = highest peak in region
            all_sorted = sorted(valid_neighbors + [ele_m], reverse=True)
            ranking = all_sorted.index(ele_m) + 1

            median_neighbor = sorted(valid_neighbors)[len(valid_neighbors) // 2]
            relative_dominance = round(ele_m - median_neighbor, 1)

    return TopographicContext(
        elevation_m=ele_m,
        elevation_source=source,
        topographic_category=category,
        relative_dominance_m=relative_dominance,
        is_viewpoint_indicated=is_viewpoint,
        local_relief_ranking=ranking,
    )


def format_topographic_presentation(
    context: TopographicContext,
    tags: Dict[str, str],
    terrain_category: str,
    name: str = "",
) -> TopographicPresentation:
    """Format an auditable presentation object suitable for place cards without misleading claims."""
    # 1. Elevation label & provenance
    if context.elevation_m is not None:
        if context.elevation_source == "tag_verified_metres":
            elevation_display = f"{context.elevation_m:,.0f} m (OSM verified)"
            elevation_provenance = "OSM tag verified metres"
        elif context.elevation_source == "tag_converted_feet":
            raw_ele = tags.get("ele") or tags.get("elevation") or ""
            elevation_display = f"~{context.elevation_m:,.0f} m (Converted from {raw_ele.strip()})"
            elevation_provenance = f"Converted from imperial units ({raw_ele.strip()})"
        else:
            elevation_display = f"~{context.elevation_m:,.0f} m"
            elevation_provenance = "Estimated or unverified unit"
    elif terrain_category == "hills_peaks":
        elevation_display = "Unspecified in OSM"
        elevation_provenance = "Elevation tag missing or unverified"
    else:
        elevation_display = None
        elevation_provenance = "Not applicable"

    # 2. Scale category badge
    category_badges = {
        TopographicCategory.MAJOR_SUMMIT: "🏔️ Major Mountain Summit (>2,000m)",
        TopographicCategory.PROMINENT_PEAK: "⛰️ Prominent Regional Peak (1,400–2,000m)",
        TopographicCategory.FOOTHILL_SUMMIT: "🌄 Foothill Summit (700–1,400m)",
        TopographicCategory.RIDGE_OR_CLIFF: "🧗 Elevated Ridge / Cliff Face",
        TopographicCategory.LOW_HILL_OR_KNOLL: "🌿 Low Hill / Knoll (<700m)",
        TopographicCategory.UNCLASSIFIED_ELEVATION: (
            "⛰️ Mountain / Hill (Elevation Unspecified)"
            if terrain_category == "hills_peaks"
            else None
        ),
    }
    category_badge = category_badges.get(context.topographic_category)

    # 3. Local rank display (strictly avoiding calling it 'prominence')
    local_rank_display = (
        f"Local Elevation Rank: #{context.local_relief_ranking} among nearby peaks"
        if context.local_relief_ranking is not None
        else None
    )

    # 4. Relative relief vs median summit
    if context.relative_dominance_m is not None:
        sign = "+" if context.relative_dominance_m >= 0 else ""
        relative_relief_display = f"{sign}{context.relative_dominance_m:.0f} m relative to local median summit"
    else:
        relative_relief_display = None

    # 5. Viewpoint badge & documented evidence
    viewpoint_badge = None
    viewpoint_evidence = None
    if context.is_viewpoint_indicated:
        viewpoint_badge = "🌅 Scenic Viewpoint / Lookout"
        if tags.get("tourism") == "viewpoint":
            viewpoint_evidence = "Tagged tourism=viewpoint in OSM"
        elif tags.get("viewpoint") in ("yes", "panoramic"):
            viewpoint_evidence = f"Tagged viewpoint={tags.get('viewpoint')} in OSM"
        else:
            text = f"{name} {tags.get('description', '')}".lower()
            matching_kw = next(
                (kw for kw in ("sunset point", "sunrise point", "lookout", "view point", "viewpoint", "monkey point", "panoramic") if kw in text),
                "lookout",
            )
            viewpoint_evidence = f"Identified from title/description cue ('{matching_kw}')"

    # 6. Should render logic
    should_render = (
        terrain_category == "hills_peaks"
        or context.elevation_m is not None
        or context.is_viewpoint_indicated
    )

    return TopographicPresentation(
        should_render=should_render,
        elevation_display=elevation_display,
        elevation_provenance=elevation_provenance,
        category_badge=category_badge,
        local_rank_display=local_rank_display,
        relative_relief_display=relative_relief_display,
        viewpoint_badge=viewpoint_badge,
        viewpoint_evidence=viewpoint_evidence,
        safety_advisory=context.safety_advisory,
        context=context,
    )


def enrich_places_with_topography(
    places: Sequence[Any],
) -> Dict[str, TopographicPresentation]:
    """Batch-enrich a collection of places with auditable topographic presentations.

    Extracts neighbor elevations for hills/peaks, calculates relative heights and
    ordinal elevation ranks, and returns a dictionary of place_id -> TopographicPresentation.
    """
    # Pass 1: Collect valid elevations from all places in the search group
    elevations: List[float] = []
    for p in places:
        tags = getattr(p, "tags", None)
        if tags is None and isinstance(p, dict):
            tags = p.get("tags", {})
        tags = tags or {}
        ele_m, _ = parse_elevation_from_tags(tags)
        if ele_m is not None:
            elevations.append(ele_m)

    # Pass 2: Generate presentation profiles
    presentations: Dict[str, TopographicPresentation] = {}
    for p in places:
        pid = getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else None)
        lat = getattr(p, "latitude", None) or (p.get("latitude") if isinstance(p, dict) else 0.0)
        lon = getattr(p, "longitude", None) or (p.get("longitude") if isinstance(p, dict) else 0.0)
        tags = getattr(p, "tags", None) or (p.get("tags", {}) if isinstance(p, dict) else {})
        cat = getattr(p, "terrain_category", None) or (p.get("category", "") if isinstance(p, dict) else "")
        name = getattr(p, "display_name", None) or (p.get("name", "") if isinstance(p, dict) else "")

        ctx = compute_topographic_context(
            feature_lat=float(lat),
            feature_lon=float(lon),
            tags=tags or {},
            neighboring_elevations=elevations,
        )

        pres = format_topographic_presentation(
            context=ctx,
            tags=tags or {},
            terrain_category=str(cat),
            name=str(name),
        )

        if pid:
            presentations[pid] = pres
            # Optionally attach to Place instance if it has __dict__
            if hasattr(p, "topographic_context"):
                try:
                    setattr(p, "topographic_context", pres.to_dict())
                except Exception:
                    pass

    return presentations


def batch_evaluate_peaks_topography(
    peaks: Sequence[Dict[str, Any]]
) -> List[TopographicContext]:
    """Batch-evaluate topographic context for a collection of peaks in a region.

    Computes local relief rankings and relative dominance across the peer group.
    """
    # Pass 1: Parse all elevations
    parsed_elevations = [parse_elevation_from_tags(p.get("tags", {}))[0] for p in peaks]
    valid_elevations = [e for e in parsed_elevations if e is not None]

    # Pass 2: Evaluate individual contexts with neighbor awareness
    contexts: List[TopographicContext] = []
    for p in peaks:
        lat = float(p.get("latitude", 0.0))
        lon = float(p.get("longitude", 0.0))
        tags = p.get("tags", {})
        ctx = compute_topographic_context(
            feature_lat=lat,
            feature_lon=lon,
            tags=tags,
            neighboring_elevations=valid_elevations,
        )
        contexts.append(ctx)

    return contexts
