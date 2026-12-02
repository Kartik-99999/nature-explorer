"""Multi-factor relevance ranking engine for Nature Explorer.

This module provides transparent, deterministic relevance ranking that balances:
1. Proximity decay (smooth half-decay curve).
2. Prominence and natural feature distinctiveness (named landmarks, protected reserves, peaks).
3. Evidence quality and classification certainty (strongly supported facts vs inferences).
4. Accessibility verification and safety restrictions (explicit public rights of way vs private/restricted).

Maintains complete transparency:
- Every score is backed by inspectable sub-scores and deterministic reason codes.
- Orthogonal dimensions are not collapsed into an unvalidated scalar without provenance.
- Deterministic canonical tie-breaking guarantees 100% input-order stability.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from models.evidence import (
    AccessVerificationTier,
    EvidenceCertaintyTier,
    PlaceEvidenceProfile,
    ProminenceTier,
)
from models.place import Place
from services.evidence import evaluate_place_evidence

logger = logging.getLogger(__name__)

# Default ranking parameters
DEFAULT_HALF_DECAY_DISTANCE_KM: float = 3.0
DEFAULT_WEIGHT_PROXIMITY: float = 0.35
DEFAULT_WEIGHT_PROMINENCE: float = 0.30
DEFAULT_WEIGHT_EVIDENCE: float = 0.20
DEFAULT_WEIGHT_ACCESS: float = 0.15

# Sub-score lookup mappings
PROMINENCE_SCORES: Dict[ProminenceTier, float] = {
    ProminenceTier.PREMIER_REGIONAL: 1.00,
    ProminenceTier.LOCAL_NAMED: 0.65,
    ProminenceTier.UNNAMED_NATURAL: 0.35,
    ProminenceTier.LOW_AMENITY_UTILITY: 0.05,
}

EVIDENCE_SCORES: Dict[EvidenceCertaintyTier, float] = {
    EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT: 1.00,
    EvidenceCertaintyTier.REASONABLE_INFERENCE: 0.60,
    EvidenceCertaintyTier.MISSING_INFORMATION: 0.40,
    EvidenceCertaintyTier.CONFLICTING_EVIDENCE: 0.10,
    EvidenceCertaintyTier.SERVICE_DEGRADED: 0.30,
}

ACCESS_SCORES: Dict[AccessVerificationTier, float] = {
    AccessVerificationTier.EXPLICIT_PUBLIC: 1.00,
    AccessVerificationTier.PERMISSIVE: 0.60,
    AccessVerificationTier.UNVERIFIED: 0.00,
    AccessVerificationTier.EXPLICIT_RESTRICTED: -1.50,  # Strict penalty against recommending restricted sites
}


@dataclass(frozen=True)
class RelevanceScoreBreakdown:
    """Inspectable breakdown of all factors contributing to a place's ranking."""

    proximity_score: float
    prominence_score: float
    evidence_score: float
    access_score: float
    composite_score: float
    reason_codes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "proximity_score": round(self.proximity_score, 4),
            "prominence_score": round(self.prominence_score, 4),
            "evidence_score": round(self.evidence_score, 4),
            "access_score": round(self.access_score, 4),
            "composite_score": round(self.composite_score, 4),
            "reason_codes": list(self.reason_codes),
        }


@dataclass(frozen=True)
class RelevanceRankingResult:
    """Envelope containing ranked places, evidence profiles, score breakdowns, and quarantined ineligible places."""

    ranked_places: List[Place]
    scores: Dict[str, float]
    breakdowns: Dict[str, RelevanceScoreBreakdown]
    evidence_profiles: Dict[str, PlaceEvidenceProfile]
    ineligible_places: List[Place] = field(default_factory=list)
    ineligible_count: int = 0


def calculate_proximity_score(distance_km: Optional[float], half_decay_km: float) -> float:
    """Calculate proximity score via smooth rational half-decay function.

    Formula: S_prox(d) = 1.0 / (1.0 + (d / d0))
    Yields 1.0 at d=0, 0.5 at d=d0, and decays smoothly without step artifacts.
    """
    if distance_km is None or distance_km < 0:
        return 0.0
    return 1.0 / (1.0 + (distance_km / half_decay_km))


def compute_place_relevance(
    place: Place,
    evidence: PlaceEvidenceProfile,
    half_decay_km: float = DEFAULT_HALF_DECAY_DISTANCE_KM,
    weight_proximity: float = DEFAULT_WEIGHT_PROXIMITY,
    weight_prominence: float = DEFAULT_WEIGHT_PROMINENCE,
    weight_evidence: float = DEFAULT_WEIGHT_EVIDENCE,
    weight_access: float = DEFAULT_WEIGHT_ACCESS,
) -> RelevanceScoreBreakdown:
    """Compute transparent multi-factor relevance breakdown for a single place."""
    # 1. Proximity factor
    dist = place.distance_km if place.distance_km is not None else float("inf")
    s_prox = calculate_proximity_score(dist, half_decay_km)

    # 2. Prominence factor
    prom_tier = evidence.prominence.tier
    s_prom = PROMINENCE_SCORES.get(prom_tier, 0.35)

    # 3. Evidence certainty factor
    ev_tier = evidence.classification.tier
    s_ev = EVIDENCE_SCORES.get(ev_tier, 0.40)

    # 4. Access & safety factor
    acc_tier = evidence.access.verification_tier
    s_acc = ACCESS_SCORES.get(acc_tier, 0.00)

    # Composite weighted score
    composite = (
        (weight_proximity * s_prox)
        + (weight_prominence * s_prom)
        + (weight_evidence * s_ev)
        + (weight_access * s_acc)
    )

    return RelevanceScoreBreakdown(
        proximity_score=s_prox,
        prominence_score=s_prom,
        evidence_score=s_ev,
        access_score=s_acc,
        composite_score=composite,
        reason_codes=list(evidence.reason_codes),
    )


def partition_by_eligibility(
    places: Sequence[Place],
    evidence_profiles: Optional[Dict[str, PlaceEvidenceProfile]] = None,
) -> Tuple[List[Place], List[Place], Dict[str, PlaceEvidenceProfile]]:
    """Partition places into eligible and ineligible sets based on mandatory safety and access policy.

    Guarantees:
    - Pure function: never mutates input Place objects.
    - Explicit access prohibitions (private/restricted), active hazards (quarries, wastewater),
      and artificial utility trenches are quarantined into ineligible_places.
    - Features with unverified/unknown access remain eligible with transparent disclaimers.
    - Returns (eligible_places, ineligible_places, evidence_profiles).
    """
    profiles: Dict[str, PlaceEvidenceProfile] = dict(evidence_profiles or {})
    for p in places:
        if p.id not in profiles:
            profiles[p.id] = evaluate_place_evidence(p)

    eligible: List[Place] = []
    ineligible: List[Place] = []
    for p in places:
        prof = profiles[p.id]
        if prof.eligibility and not prof.eligibility.is_eligible:
            ineligible.append(p)
        else:
            eligible.append(p)

    return eligible, ineligible, profiles


def rank_places_by_relevance(
    places: Sequence[Place],
    limit: Optional[int] = None,
    evidence_profiles: Optional[Dict[str, PlaceEvidenceProfile]] = None,
    half_decay_km: float = DEFAULT_HALF_DECAY_DISTANCE_KM,
    weight_proximity: float = DEFAULT_WEIGHT_PROXIMITY,
    weight_prominence: float = DEFAULT_WEIGHT_PROMINENCE,
    weight_evidence: float = DEFAULT_WEIGHT_EVIDENCE,
    weight_access: float = DEFAULT_WEIGHT_ACCESS,
    enforce_eligibility: bool = True,
) -> RelevanceRankingResult:
    """Deterministically rank a sequence of Place candidates by multi-factor relevance.

    Guarantees:
    - Pure function: never mutates input Place objects.
    - When enforce_eligibility=True, strictly gates out confirmed access prohibitions,
      active hazards, and utility trenches from recommended results.
    - Canonical deterministic tie-breaking ensures 100% input-order stability.
    - Preserves all inspectable sub-scores, quarantined items, and evidence profiles.
    """
    if not places:
        return RelevanceRankingResult(
            ranked_places=[],
            scores={},
            breakdowns={},
            evidence_profiles={},
            ineligible_places=[],
            ineligible_count=0,
        )

    # Ensure evidence profiles are computed
    profiles: Dict[str, PlaceEvidenceProfile] = dict(evidence_profiles or {})
    for p in places:
        if p.id not in profiles:
            profiles[p.id] = evaluate_place_evidence(p)

    # Partition by eligibility policy if enforcement is active
    if enforce_eligibility:
        eligible_candidates, ineligible_candidates, profiles = partition_by_eligibility(
            places, evidence_profiles=profiles
        )
    else:
        eligible_candidates = list(places)
        ineligible_candidates = []

    # Compute score breakdown for all eligible candidates
    breakdowns: Dict[str, RelevanceScoreBreakdown] = {}
    scores: Dict[str, float] = {}

    for p in places:
        bd = compute_place_relevance(
            place=p,
            evidence=profiles[p.id],
            half_decay_km=half_decay_km,
            weight_proximity=weight_proximity,
            weight_prominence=weight_prominence,
            weight_evidence=weight_evidence,
            weight_access=weight_access,
        )
        breakdowns[p.id] = bd
        scores[p.id] = round(bd.composite_score, 4)

    # Canonical sorting with deterministic multi-level tie-breaking:
    # 1. Higher composite score first (-round(score, 4))
    # 2. Closer distance first
    # 3. Closer representative centroid distance first (tie-breaker for extended features)
    # 4. Terrain category alphabetical
    # 5. OSM type ('node', 'relation', 'way')
    # 6. OSM ID numeric ascending
    def sort_key(p: Place) -> Tuple[float, float, float, str, str, int]:
        dist = p.distance_km if p.distance_km is not None else float("inf")
        c_dist = p.center_distance_km if p.center_distance_km is not None else dist
        score = scores.get(p.id, 0.0)
        return (-score, dist, c_dist, p.terrain_category, p.osm_type, p.osm_id)

    ranked = sorted(eligible_candidates, key=sort_key)
    if limit is not None and limit > 0:
        ranked = ranked[:limit]

    return RelevanceRankingResult(
        ranked_places=ranked,
        scores=scores,
        breakdowns=breakdowns,
        evidence_profiles=profiles,
        ineligible_places=ineligible_candidates,
        ineligible_count=len(ineligible_candidates),
    )
