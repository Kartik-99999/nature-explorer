"""Tests for the Nature Explorer structured evidence model and evaluation service.

Verifies:
- Classification certainty tiers (FACT, INFERRED, MISSING_INFORMATION, CONFLICTING_EVIDENCE).
- Spatial precision tiers and uncertainty radii.
- Access verification levels and safety disclaimers.
- Prominence tiers and reason code determinism.
- Strict immutability (zero mutation of Place objects).
"""

from __future__ import annotations

import copy
from typing import Dict

import pytest

from models.evidence import (
    AccessVerificationTier,
    EligibilityDecision,
    EligibilityStatus,
    EvidenceCertaintyTier,
    PlaceEvidenceProfile,
    ProminenceTier,
    SpatialPrecisionTier,
)
from models.place import Place
from services.evidence import (
    evaluate_access_evidence,
    evaluate_classification_evidence,
    evaluate_eligibility_policy,
    evaluate_place_evidence,
    evaluate_prominence_evidence,
    evaluate_spatial_evidence,
)


def _make_place(
    id: str = "way/123",
    name: str = "Sample Feature",
    terrain_category: str = "lakes",
    tags: Dict[str, str] = None,
    geometry_type: str = "way_center",
    distance_km: float = 1.5,
) -> Place:
    tags_dict = tags or {"natural": "water", "water": "lake"}
    osm_type, osm_id_str = id.split("/")
    return Place(
        id=id,
        osm_type=osm_type,
        osm_id=int(osm_id_str),
        name=name,
        display_name=name,
        terrain_category=terrain_category,
        latitude=30.7,
        longitude=76.8,
        tags=tags_dict,
        geometry_type=geometry_type,
        distance_km=distance_km,
    )


def test_classification_explicit_lake_is_fact():
    p = _make_place(tags={"natural": "water", "water": "lake"})
    cls_ev, reasons = evaluate_classification_evidence(p)
    assert cls_ev.tier == EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT
    assert cls_ev.is_conflicted is False
    assert "TAG_EXPLICIT_WATER_LAKE" in reasons


def test_classification_water_missing_subtype_is_missing_info():
    p = _make_place(tags={"natural": "water"})
    cls_ev, reasons = evaluate_classification_evidence(p)
    assert cls_ev.tier == EvidenceCertaintyTier.MISSING_INFORMATION
    assert "TAG_WATER_MISSING_SUBTYPE" in reasons


def test_classification_artificial_drain_is_inference():
    p = _make_place(
        id="way/456",
        terrain_category="streams",
        tags={"waterway": "drain"},
    )
    cls_ev, reasons = evaluate_classification_evidence(p)
    assert cls_ev.tier == EvidenceCertaintyTier.REASONABLE_INFERENCE
    assert "INFERRED_ARTIFICIAL_WATERWAY" in reasons


def test_classification_industrial_landuse_triggers_conflict():
    p = _make_place(
        tags={"natural": "water", "landuse": "industrial", "industrial": "wastewater_plant"}
    )
    cls_ev, reasons = evaluate_classification_evidence(p)
    assert cls_ev.tier == EvidenceCertaintyTier.CONFLICTING_EVIDENCE
    assert cls_ev.is_conflicted is True
    assert "CONFLICT_LANDUSE_INDUSTRIAL" in reasons


def test_spatial_precision_tiers():
    p_node = _make_place(id="node/1", geometry_type="node_point")
    s_node, _ = evaluate_spatial_evidence(p_node)
    assert s_node.precision_tier == SpatialPrecisionTier.EXACT_POINT
    assert s_node.is_boundary_approximate is False
    assert s_node.estimated_uncertainty_radius_m <= 15.0

    p_way = _make_place(id="way/2", geometry_type="way_center")
    s_way, _ = evaluate_spatial_evidence(p_way)
    assert s_way.precision_tier == SpatialPrecisionTier.APPROXIMATE_WAY_CENTER
    assert s_way.is_boundary_approximate is True

    p_rel = _make_place(id="relation/3", geometry_type="relation_center")
    s_rel, _ = evaluate_spatial_evidence(p_rel)
    assert s_rel.precision_tier == SpatialPrecisionTier.APPROXIMATE_RELATION_CENTER
    assert s_rel.is_boundary_approximate is True


def test_access_evaluation_explicit_public_vs_restricted():
    p_pub = _make_place(tags={"access": "public", "natural": "wood"})
    a_pub, _ = evaluate_access_evidence(p_pub)
    assert a_pub.verification_tier == AccessVerificationTier.EXPLICIT_PUBLIC

    p_priv = _make_place(tags={"access": "private", "natural": "wood"})
    a_priv, _ = evaluate_access_evidence(p_priv)
    assert a_priv.verification_tier == AccessVerificationTier.EXPLICIT_RESTRICTED

    p_unv = _make_place(tags={"natural": "wood"})
    a_unv, _ = evaluate_access_evidence(p_unv)
    assert a_unv.verification_tier == AccessVerificationTier.UNVERIFIED
    assert "unverified" in a_unv.disclaimer.lower()


def test_prominence_evaluation_premier_vs_low_utility():
    # Premier: National park / nature reserve
    p_premier = _make_place(
        id="relation/10",
        name="Pinjore Valley Reserve",
        tags={"leisure": "nature_reserve", "natural": "wood"},
    )
    prom_p, _ = evaluate_prominence_evidence(p_premier, EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT, False)
    assert prom_p.tier == ProminenceTier.PREMIER_REGIONAL
    assert prom_p.is_protected_area is True

    # Low utility: roadside drain ditch
    p_utility = _make_place(
        id="way/20",
        name="",
        tags={"waterway": "drain"},
    )
    prom_u, _ = evaluate_prominence_evidence(p_utility, EvidenceCertaintyTier.REASONABLE_INFERENCE, False)
    assert prom_u.tier == ProminenceTier.LOW_AMENITY_UTILITY


def test_evaluate_place_evidence_zero_mutation():
    p = _make_place(
        id="way/999",
        name="Preserved Place",
        tags={"natural": "water", "water": "lake", "access": "public"},
    )
    p_clone = copy.deepcopy(p)
    evidence = evaluate_place_evidence(p)

    assert p == p_clone
    assert evidence.place_id == p.id
    assert evidence.classification.tier == EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT
    assert evidence.access.verification_tier == AccessVerificationTier.EXPLICIT_PUBLIC
    assert len(evidence.reason_codes) >= 3

    # Check serialization
    d = evidence.to_dict()
    assert d["place_id"] == "way/999"
    assert "classification" in d
    assert "spatial" in d
    assert "access" in d
    assert "prominence" in d
    assert "reason_codes" in d
    assert "eligibility" in d
    assert d["eligibility"]["status"] == "ELIGIBLE"


def test_eligibility_policy_prohibits_restricted_access():
    for restricted_tag in [
        {"access": "no"},
        {"access": "private"},
        {"access": "customers"},
        {"access": "destination"},
        {"foot": "no"},
    ]:
        p = _make_place(id="way/101", tags=restricted_tag)
        access_ev, _ = evaluate_access_evidence(p)
        cls_ev, _ = evaluate_classification_evidence(p)
        decision, reasons = evaluate_eligibility_policy(p, access_ev, cls_ev)

        assert decision.is_eligible is False
        assert decision.status == EligibilityStatus.INELIGIBLE_RESTRICTED
        assert decision.reason_code == "POLICY_EXCLUDED_RESTRICTED_ACCESS"
        assert "POLICY_EXCLUDED_RESTRICTED_ACCESS" in reasons


def test_eligibility_policy_prohibits_hazards():
    for hazard_tag in [
        {"landuse": "quarry", "natural": "water"},
        {"landuse": "landfill", "natural": "wood"},
        {"industrial": "factory", "waterway": "river"},
    ]:
        p = _make_place(id="way/102", tags=hazard_tag)
        access_ev, _ = evaluate_access_evidence(p)
        cls_ev, _ = evaluate_classification_evidence(p)
        decision, reasons = evaluate_eligibility_policy(p, access_ev, cls_ev)

        assert decision.is_eligible is False
        assert decision.status == EligibilityStatus.INELIGIBLE_HAZARD
        assert decision.reason_code == "POLICY_EXCLUDED_HAZARDOUS_FACILITY"
        assert "POLICY_EXCLUDED_HAZARDOUS_FACILITY" in reasons


def test_eligibility_policy_prohibits_utility_culverts_and_ditches():
    # Culvert underground
    p_culvert = _make_place(id="way/103", tags={"tunnel": "culvert", "waterway": "stream"})
    a_culvert, _ = evaluate_access_evidence(p_culvert)
    c_culvert, _ = evaluate_classification_evidence(p_culvert)
    d_culvert, _ = evaluate_eligibility_policy(p_culvert, a_culvert, c_culvert)
    assert d_culvert.is_eligible is False
    assert d_culvert.status == EligibilityStatus.INELIGIBLE_UTILITY
    assert d_culvert.reason_code == "POLICY_EXCLUDED_ARTIFICIAL_UTILITY"

    # Pure roadside ditch
    p_ditch = _make_place(id="way/104", tags={"waterway": "ditch"})
    a_ditch, _ = evaluate_access_evidence(p_ditch)
    c_ditch, _ = evaluate_classification_evidence(p_ditch)
    d_ditch, _ = evaluate_eligibility_policy(p_ditch, a_ditch, c_ditch)
    assert d_ditch.is_eligible is False
    assert d_ditch.status == EligibilityStatus.INELIGIBLE_UTILITY


def test_eligibility_policy_allows_eligible_destinations():
    # Explicit public park
    p_pub = _make_place(id="way/105", tags={"leisure": "park", "natural": "wood", "access": "public"})
    a_pub, _ = evaluate_access_evidence(p_pub)
    c_pub, _ = evaluate_classification_evidence(p_pub)
    d_pub, reasons_pub = evaluate_eligibility_policy(p_pub, a_pub, c_pub)
    assert d_pub.is_eligible is True
    assert d_pub.status == EligibilityStatus.ELIGIBLE
    assert d_pub.reason_code == "POLICY_ELIGIBLE_PUBLIC_VERIFIED"
    assert "POLICY_ELIGIBLE_PUBLIC_VERIFIED" in reasons_pub

    # Permissive trail
    p_perm = _make_place(id="way/106", tags={"highway": "path", "access": "permissive"})
    a_perm, _ = evaluate_access_evidence(p_perm)
    c_perm, _ = evaluate_classification_evidence(p_perm)
    d_perm, reasons_perm = evaluate_eligibility_policy(p_perm, a_perm, c_perm)
    assert d_perm.is_eligible is True
    assert d_perm.status == EligibilityStatus.ELIGIBLE
    assert d_perm.reason_code == "POLICY_ELIGIBLE_PERMISSIVE_ACCESS"
    assert "POLICY_ELIGIBLE_PERMISSIVE_ACCESS" in reasons_perm

    # Unverified natural lake
    p_unv = _make_place(id="way/107", tags={"natural": "water", "water": "lake"})
    a_unv, _ = evaluate_access_evidence(p_unv)
    c_unv, _ = evaluate_classification_evidence(p_unv)
    d_unv, reasons_unv = evaluate_eligibility_policy(p_unv, a_unv, c_unv)
    assert d_unv.is_eligible is True
    assert d_unv.status == EligibilityStatus.ELIGIBLE
    assert d_unv.reason_code == "POLICY_ELIGIBLE_UNVERIFIED_UNCERTAIN"
    assert "POLICY_ELIGIBLE_UNVERIFIED_UNCERTAIN" in reasons_unv

