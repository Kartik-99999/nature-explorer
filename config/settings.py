"""Configuration settings for Nature Explorer.

Defines runtime environment configurations, feature flags, and tuning parameters
for search orchestration, diversity re-ranking, and service protection.
"""

from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# Feature Flags
# ---------------------------------------------------------------------------

# Presentation Diversity: Capped-affinity re-ranking to prevent repetitive
# adjacent segments of linear/area features (e.g. rivers/forests) from crowding
# out diverse natural biomes in primary results.
# Default is strictly False for legacy compatibility.
ENABLE_PRESENTATION_DIVERSITY: bool = os.getenv(
    "ENABLE_PRESENTATION_DIVERSITY", "false"
).lower() in ("true", "1", "yes")

# Multi-Factor Relevance Ranking: Re-ranks candidates balancing proximity decay,
# natural feature prominence, evidence certainty, and accessibility safety.
# Default is strictly False for backward compatibility.
ENABLE_RELEVANCE_RANKING: bool = os.getenv(
    "ENABLE_RELEVANCE_RANKING", "false"
).lower() in ("true", "1", "yes")

# User-Oriented Ranking Modes:
# - 'closest': Legacy distance-only ascending sorting (deterministic).
# - 'recommended': Multi-factor relevance scoring with mandatory access/hazard eligibility gating.
DEFAULT_RANKING_MODE: str = os.getenv("DEFAULT_RANKING_MODE", "closest")
VALID_RANKING_MODES: tuple[str, ...] = ("closest", "recommended")

# Geometric Identity Resolution (EXPERIMENTAL / DISABLED):
# Disjoint-set clustering of contiguous OSM ways. Kept disabled due to
# adversarial false merges and requirement for Overpass 'out body center bb;'.
ENABLE_GEOMETRIC_IDENTITY_RESOLUTION: bool = False

# Hybrid Search Routing (EXPERIMENTAL / DISABLED):
# Intelligently routes queries within indexed regional PBF boundaries to local
# SQLite storage for sub-5ms responses, falling back to Overpass outside coverage.
# Default is strictly False to preserve production baseline.
ENABLE_HYBRID_SEARCH_ROUTING: bool = os.getenv(
    "ENABLE_HYBRID_SEARCH_ROUTING", "false"
).lower() in ("true", "1", "yes")

# Topographic Elevation & Viewpoint Badges (EXPERIMENTAL / DISABLED):
# Enriches place result cards with normalized elevation, relative relief rank,
# scenic viewpoint indicators, and mountain hazard safety advisories.
# Default is strictly False to preserve production baseline.
ENABLE_TOPOGRAPHIC_ELEVATION_BADGES: bool = os.getenv(
    "ENABLE_TOPOGRAPHIC_ELEVATION_BADGES", "false"
).lower() in ("true", "1", "yes")

# ---------------------------------------------------------------------------
# Relevance Ranking Configuration Parameters
# ---------------------------------------------------------------------------

RELEVANCE_HALF_DECAY_KM: float = float(os.getenv("RELEVANCE_HALF_DECAY_KM", "3.0"))
RELEVANCE_WEIGHT_PROXIMITY: float = float(os.getenv("RELEVANCE_WEIGHT_PROXIMITY", "0.35"))
RELEVANCE_WEIGHT_PROMINENCE: float = float(os.getenv("RELEVANCE_WEIGHT_PROMINENCE", "0.30"))
RELEVANCE_WEIGHT_EVIDENCE: float = float(os.getenv("RELEVANCE_WEIGHT_EVIDENCE", "0.20"))
RELEVANCE_WEIGHT_ACCESS: float = float(os.getenv("RELEVANCE_WEIGHT_ACCESS", "0.15"))

# ---------------------------------------------------------------------------
# Presentation Diversity Configuration Parameters
# ---------------------------------------------------------------------------

# Maximum times a single distinctive named feature can appear in the primary list
# within its local/regional spatial cell.
DIVERSITY_MAX_PER_NAME: int = int(os.getenv("DIVERSITY_MAX_PER_NAME", "1"))

# Maximum times generic or unnamed features can appear in the primary list
# within a single local spatial cell (e.g. 2 generic nullahs per valley).
DIVERSITY_MAX_PER_LOCAL_GROUP: int = int(os.getenv("DIVERSITY_MAX_PER_LOCAL_GROUP", "2"))

# Spatial cell size (in kilometres) for local generic/unnamed feature grouping.
# Prevents grouping all unnamed features across a 25 km search area into one bucket.
DIVERSITY_LOCAL_CELL_SIZE_KM: float = float(os.getenv("DIVERSITY_LOCAL_CELL_SIZE_KM", "3.0"))

# Spatial cell size (in kilometres) for named feature grouping.
# Separates identically named features that are distant from each other (e.g., > 15 km).
DIVERSITY_NAMED_CELL_SIZE_KM: float = float(os.getenv("DIVERSITY_NAMED_CELL_SIZE_KM", "15.0"))
