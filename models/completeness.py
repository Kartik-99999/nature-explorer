"""Data models for candidate completeness, stage accounting, and spatial accuracy.

Provides structured auditing for the 10-stage retrieval funnel in Nature Explorer,
guaranteeing that every candidate from raw Overpass response through final presentation
is strictly accounted for without silent loss or double counting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class SpatialInclusionStatus(str, Enum):
    """Classification of a candidate's geographic inclusion within a search radius."""

    VERIFIED_INSIDE = "VERIFIED_INSIDE"
    """Candidate's exact point or full geometry is strictly within the search radius."""

    EXTENDED_GEOMETRY_INTERSECTING = "EXTENDED_GEOMETRY_INTERSECTING"
    """Linear or polygonal feature whose representative center lies outside the radius,
    but whose physical geometry was proven to intersect the search circle by upstream Overpass."""

    BOUNDARY_UNCERTAIN = "BOUNDARY_UNCERTAIN"
    """Candidate is within the geodesic uncertainty margin of the search boundary (e.g. ±15m)."""

    UNCERTAIN_CACHE_REUSE = "UNCERTAIN_CACHE_REUSE"
    """Feature reused from a larger-radius cache whose center lies outside the smaller radius
    and whose physical geometry intersection cannot be verified without upstream re-query."""

    VERIFIED_OUTSIDE = "VERIFIED_OUTSIDE"
    """Candidate is strictly outside the search radius (e.g. bounding box lower bound > radius)."""


class CoverageStatus(str, Enum):
    """Classification of regional database spatial coverage for a query circle."""

    FULL_COVERAGE = "FULL_COVERAGE"
    """The entire query circle lies strictly within the regional extract bounding box."""

    PARTIAL_COVERAGE = "PARTIAL_COVERAGE"
    """The query circle intersects the regional boundary; data beyond the boundary is missing."""

    OUT_OF_COVERAGE = "OUT_OF_COVERAGE"
    """The query origin or circle lies completely outside the regional extract bounding box."""


class FunnelStage(str, Enum):
    """The 10 auditable stages of candidate retrieval and presentation."""

    STAGE_1_UPSTREAM_RAW = "STAGE_1_UPSTREAM_RAW"
    STAGE_2_RESPONSE_VALIDATED = "STAGE_2_RESPONSE_VALIDATED"
    STAGE_3_NORMALIZED = "STAGE_3_NORMALIZED"
    STAGE_4_PRIMITIVE_DEDUPED = "STAGE_4_PRIMITIVE_DEDUPED"
    STAGE_5_RADIUS_FILTERED = "STAGE_5_RADIUS_FILTERED"
    STAGE_6_CACHE_FILTERED = "STAGE_6_CACHE_FILTERED"
    STAGE_7_ELIGIBILITY_GATED = "STAGE_7_ELIGIBILITY_GATED"
    STAGE_8_PRIMARY_PRESENTED = "STAGE_8_PRIMARY_PRESENTED"
    STAGE_9_DIVERSITY_DEFERRED = "STAGE_9_DIVERSITY_DEFERRED"
    STAGE_10_LIMIT_TRUNCATED = "STAGE_10_LIMIT_TRUNCATED"


class ExclusionReason(str, Enum):
    """Explicit reasons for candidate exclusion, quarantine, or deferral."""

    MALFORMED_STRUCTURE = "MALFORMED_STRUCTURE"
    MISSING_COORDINATES = "MISSING_COORDINATES"
    DUPLICATE_PRIMITIVE = "DUPLICATE_PRIMITIVE"
    OUTSIDE_RADIUS_POINT = "OUTSIDE_RADIUS_POINT"
    OUTSIDE_RADIUS_BOUNDS = "OUTSIDE_RADIUS_BOUNDS"
    UNCERTAIN_CACHE_RADIUS = "UNCERTAIN_CACHE_RADIUS"
    QUARANTINED_RESTRICTED = "QUARANTINED_RESTRICTED"
    QUARANTINED_HAZARD = "QUARANTINED_HAZARD"
    QUARANTINED_UTILITY = "QUARANTINED_UTILITY"
    DEFERRED_DIVERSITY_NAME = "DEFERRED_DIVERSITY_NAME"
    DEFERRED_DIVERSITY_SPATIAL = "DEFERRED_DIVERSITY_SPATIAL"
    TRUNCATED_USER_LIMIT = "TRUNCATED_USER_LIMIT"


@dataclass(frozen=True)
class CandidateCompletenessFunnel:
    """Additive accounting ledger verifying candidate flow across all retrieval stages."""

    # Stage counts
    stage_1_raw_elements: int = 0
    stage_2_validated_elements: int = 0
    stage_3_normalized_places: int = 0
    stage_4_unique_primitives: int = 0
    stage_5_radius_retained: int = 0
    stage_6_cache_retained: int = 0
    stage_7_eligible_candidates: int = 0
    stage_8_primary_presented: int = 0
    stage_9_diversity_deferred: int = 0
    stage_10_limit_truncated: int = 0

    # Categorized exclusions and rescues
    malformed_dropped: int = 0
    missing_coords_dropped: int = 0
    duplicate_primitives_merged: int = 0
    outside_radius_dropped: int = 0
    extended_geometry_rescued: int = 0
    uncertain_cache_dropped: int = 0
    ineligible_quarantined: int = 0

    # Verification flags
    is_conservation_preserved: bool = True
    audit_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert funnel ledger to serializable dictionary."""
        return {
            "stage_counts": {
                "stage_1_raw_elements": self.stage_1_raw_elements,
                "stage_2_validated_elements": self.stage_2_validated_elements,
                "stage_3_normalized_places": self.stage_3_normalized_places,
                "stage_4_unique_primitives": self.stage_4_unique_primitives,
                "stage_5_radius_retained": self.stage_5_radius_retained,
                "stage_6_cache_retained": self.stage_6_cache_retained,
                "stage_7_eligible_candidates": self.stage_7_eligible_candidates,
                "stage_8_primary_presented": self.stage_8_primary_presented,
                "stage_9_diversity_deferred": self.stage_9_diversity_deferred,
                "stage_10_limit_truncated": self.stage_10_limit_truncated,
            },
            "exclusions_and_rescues": {
                "malformed_dropped": self.malformed_dropped,
                "missing_coords_dropped": self.missing_coords_dropped,
                "duplicate_primitives_merged": self.duplicate_primitives_merged,
                "outside_radius_dropped": self.outside_radius_dropped,
                "extended_geometry_rescued": self.extended_geometry_rescued,
                "uncertain_cache_dropped": self.uncertain_cache_dropped,
                "ineligible_quarantined": self.ineligible_quarantined,
            },
            "conservation_verified": self.is_conservation_preserved,
            "audit_notes": list(self.audit_notes),
        }
