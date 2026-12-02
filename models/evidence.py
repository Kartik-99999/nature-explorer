"""Structured evidence model for Nature Explorer geographic and feature validation.

This module models provenance, classification certainty, spatial precision,
access verification, and prominence classification without collapsing orthogonal
accuracy dimensions into an unvalidated single percentage score.

Per Nature Explorer accuracy standards:
- Strongly supported facts are distinguished from uncertain inference and missing information.
- Conflicting sources and access restrictions are explicitly isolated.
- Every consequential decision carries deterministic, inspectable reason codes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class EvidenceCertaintyTier(str, Enum):
    """Calibrated evidence tier for classification and feature verification."""

    STRONGLY_SUPPORTED_FACT = "STRONGLY_SUPPORTED_FACT"
    REASONABLE_INFERENCE = "REASONABLE_INFERENCE"
    MISSING_INFORMATION = "MISSING_INFORMATION"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    SERVICE_DEGRADED = "SERVICE_DEGRADED"


class SpatialPrecisionTier(str, Enum):
    """Precision tier for representative coordinates and boundary uncertainty."""

    EXACT_POINT = "EXACT_POINT"
    APPROXIMATE_WAY_CENTER = "APPROXIMATE_WAY_CENTER"
    APPROXIMATE_RELATION_CENTER = "APPROXIMATE_RELATION_CENTER"
    DEGRADED_BOUNDS = "DEGRADED_BOUNDS"


class AccessVerificationTier(str, Enum):
    """Accessibility verification status based on explicit OpenStreetMap tags."""

    EXPLICIT_PUBLIC = "EXPLICIT_PUBLIC"
    PERMISSIVE = "PERMISSIVE"
    EXPLICIT_RESTRICTED = "EXPLICIT_RESTRICTED"
    UNVERIFIED = "UNVERIFIED"


class ProminenceTier(str, Enum):
    """Feature prominence and natural amenity classification."""

    PREMIER_REGIONAL = "PREMIER_REGIONAL"
    LOCAL_NAMED = "LOCAL_NAMED"
    UNNAMED_NATURAL = "UNNAMED_NATURAL"
    LOW_AMENITY_UTILITY = "LOW_AMENITY_UTILITY"


class EligibilityStatus(str, Enum):
    """Destination recommendation eligibility status."""

    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE_RESTRICTED = "INELIGIBLE_RESTRICTED"
    INELIGIBLE_HAZARD = "INELIGIBLE_HAZARD"
    INELIGIBLE_UTILITY = "INELIGIBLE_UTILITY"


@dataclass(frozen=True)
class EligibilityDecision:
    """Explicit gate deciding if a feature is eligible to be recommended as a destination."""

    place_id: str
    status: EligibilityStatus
    is_eligible: bool
    reason_code: str
    explanation: str
    trigger_tags: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "place_id": self.place_id,
            "status": self.status.value,
            "is_eligible": self.is_eligible,
            "reason_code": self.reason_code,
            "explanation": self.explanation,
            "trigger_tags": dict(self.trigger_tags),
        }


@dataclass(frozen=True)
class ClassificationEvidence:
    """Evidence details supporting terrain classification."""

    tier: EvidenceCertaintyTier
    matched_category: str
    primary_tags: Dict[str, str]
    sub_tags: Dict[str, str] = field(default_factory=dict)
    rule_id: str = "default_predicate"
    is_conflicted: bool = False
    conflict_details: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier.value,
            "matched_category": self.matched_category,
            "primary_tags": dict(self.primary_tags),
            "sub_tags": dict(self.sub_tags),
            "rule_id": self.rule_id,
            "is_conflicted": self.is_conflicted,
            "conflict_details": self.conflict_details,
        }


@dataclass(frozen=True)
class SpatialEvidence:
    """Evidence details regarding coordinate origin and physical boundary scale."""

    precision_tier: SpatialPrecisionTier
    geometry_type: str
    estimated_uncertainty_radius_m: float
    is_boundary_approximate: bool
    disclaimer: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "precision_tier": self.precision_tier.value,
            "geometry_type": self.geometry_type,
            "estimated_uncertainty_radius_m": self.estimated_uncertainty_radius_m,
            "is_boundary_approximate": self.is_boundary_approximate,
            "disclaimer": self.disclaimer,
        }


@dataclass(frozen=True)
class AccessEvidence:
    """Evidence regarding visitor accessibility and legal status."""

    verification_tier: AccessVerificationTier
    raw_status: str
    positive_tags: Dict[str, str] = field(default_factory=dict)
    restriction_tags: Dict[str, str] = field(default_factory=dict)
    disclaimer: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verification_tier": self.verification_tier.value,
            "raw_status": self.raw_status,
            "positive_tags": dict(self.positive_tags),
            "restriction_tags": dict(self.restriction_tags),
            "disclaimer": self.disclaimer,
        }


@dataclass(frozen=True)
class ProminenceEvidence:
    """Evidence regarding natural feature distinctiveness, naming, and scale."""

    tier: ProminenceTier
    is_named: bool
    has_elevation: bool
    elevation_m: Optional[float] = None
    is_protected_area: bool = False
    is_tourist_attraction: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier.value,
            "is_named": self.is_named,
            "has_elevation": self.has_elevation,
            "elevation_m": self.elevation_m,
            "is_protected_area": self.is_protected_area,
            "is_tourist_attraction": self.is_tourist_attraction,
        }


@dataclass(frozen=True)
class PlaceEvidenceProfile:
    """Unified, un-collapsed evidence envelope preserving multi-dimensional provenance.

    Contains discrete evidence dimensions, reason codes, and audit notes.
    Never collapses orthogonal dimensions into a single unvalidated percentage.
    """

    place_id: str
    classification: ClassificationEvidence
    spatial: SpatialEvidence
    access: AccessEvidence
    prominence: ProminenceEvidence
    eligibility: Optional[EligibilityDecision] = None
    reason_codes: List[str] = field(default_factory=list)
    audit_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "place_id": self.place_id,
            "classification": self.classification.to_dict(),
            "spatial": self.spatial.to_dict(),
            "access": self.access.to_dict(),
            "prominence": self.prominence.to_dict(),
            "reason_codes": list(self.reason_codes),
            "audit_notes": list(self.audit_notes),
        }
        if self.eligibility:
            d["eligibility"] = self.eligibility.to_dict()
        return d
