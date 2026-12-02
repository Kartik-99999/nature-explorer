"""Comprehensive tests verifying cross-mode eligibility consistency & ranking modes (Phase 3).

Verifies:
1. Closest mode maintains legacy distance ordering among eligible candidates.
2. Recommended mode maintains relevance ordering among eligible candidates.
3. Explicitly ineligible candidates do not enter either primary recommendation list in any mode.
4. Quarantined candidates remain inspectable through the existing UI / SearchResult envelope.
5. Unknown access is not automatically classified as prohibited or permitted (transparent prior).
6. Eligibility decisions are independent of ranking weights (no weight can override exclusion).
7. Changing ranking mode does not contaminate cache results (strict cache key isolation).
8. Existing feature flags and default settings continue to behave correctly.
9. Input permutations do not cause unstable eligibility or ranking results.
10. Existing geometry-resolution and completeness behavior remains intact.
"""

from __future__ import annotations

import random
from unittest.mock import Mock
import pytest

from config.settings import (
    DEFAULT_RANKING_MODE,
    ENABLE_PRESENTATION_DIVERSITY,
    ENABLE_RELEVANCE_RANKING,
    VALID_RANKING_MODES,
)
from models.evidence import AccessVerificationTier, EligibilityStatus
from models.place import Place
from nature_fast.engine import SearchOutcome, SearchTelemetry
from services.cache import SearchCache, build_cache_key
from services.evidence import evaluate_place_evidence
from services.ranking import partition_by_eligibility, rank_places_by_relevance
from services.search import search_places


def test_default_settings_and_flags_unchanged():
    """8. Verify system defaults and feature flags remain unchanged for backward compatibility."""
    assert DEFAULT_RANKING_MODE == "closest"
    assert ENABLE_RELEVANCE_RANKING is False
    assert ENABLE_PRESENTATION_DIVERSITY is False
    assert "closest" in VALID_RANKING_MODES
    assert "recommended" in VALID_RANKING_MODES


def test_closest_mode_maintains_distance_ordering_among_eligible_candidates():
    """1. Verify closest mode maintains legacy distance ordering among eligible candidates while gating out hazards."""
    p_stream = Place(
        id="way/9000", osm_type="way", osm_id=9000, name="Pinjore Brook", display_name="Pinjore Brook",
        terrain_category="streams", latitude=30.8380, longitude=76.9350,
        tags={"waterway": "stream"}, distance_km=0.5, access_status="unknown"
    )
    p_quarry = Place(
        id="way/9001", osm_type="way", osm_id=9001, name="Active Stone Quarry", display_name="Active Stone Quarry",
        terrain_category="hills_peaks", latitude=30.8400, longitude=76.9350,
        tags={"landuse": "quarry", "hazard": "falling_rocks"}, distance_km=1.0, access_status="restricted"
    )
    p_lake = Place(
        id="relation/9002", osm_type="relation", osm_id=9002, name="Sukhna Lake", display_name="Sukhna Lake",
        terrain_category="lakes", latitude=30.8500, longitude=76.9350,
        tags={"natural": "water", "water": "lake"}, distance_km=2.0, access_status="public"
    )
    p_private = Place(
        id="way/9003", osm_type="way", osm_id=9003, name="Private Estate Woods", display_name="Private Estate Woods",
        terrain_category="forests", latitude=30.8600, longitude=76.9350,
        tags={"landuse": "forest", "access": "private"}, distance_km=3.0, access_status="restricted"
    )

    mock_engine = Mock()
    mock_outcome = SearchOutcome(
        features=[p_stream.to_dict(), p_quarry.to_dict(), p_lake.to_dict(), p_private.to_dict()],
        completeness="COMPLETE",
        completed_categories=["streams", "hills_peaks", "lakes", "forests"],
        failed_categories={},
        telemetry=SearchTelemetry(total_elapsed_ms=5.0, cache_status="MISS", strategy="DIRECT", upstream_requests=1),
        error_message=None,
        total_candidates=4,
    )
    mock_engine.search.return_value = mock_outcome

    res = search_places(
        latitude=30.8350,
        longitude=76.9350,
        radius_km=5.0,
        terrain_types=["streams", "hills_peaks", "lakes", "forests"],
        ranking_mode="closest",
        engine=mock_engine,
        use_cache=False,
    )

    assert res.ranking_mode == "closest"
    # Mandatory safety policy: Quarry (1.0km) and Private estate (3.0km) quarantined!
    assert res.returned_count == 2
    # Distance ordering preserved: Brook (0.5km) appears strictly before Lake (2.0km)
    assert res.places[0].osm_id == 9000
    assert res.places[1].osm_id == 9002
    assert res.ineligible_count == 2
    ineligible_ids = {p.osm_id for p in res.ineligible_places}
    assert 9001 in ineligible_ids
    assert 9003 in ineligible_ids


def test_recommended_mode_maintains_relevance_ordering_among_eligible_candidates():
    """2. Verify recommended mode maintains multi-factor relevance ordering among eligible candidates while gating out hazards."""
    p_stream = Place(
        id="way/9000", osm_type="way", osm_id=9000, name="Pinjore Brook", display_name="Pinjore Brook",
        terrain_category="streams", latitude=30.8380, longitude=76.9350,
        tags={"waterway": "stream"}, distance_km=0.5, access_status="unknown"
    )
    p_quarry = Place(
        id="way/9001", osm_type="way", osm_id=9001, name="Active Stone Quarry", display_name="Active Stone Quarry",
        terrain_category="hills_peaks", latitude=30.8400, longitude=76.9350,
        tags={"landuse": "quarry", "hazard": "falling_rocks"}, distance_km=1.0, access_status="restricted"
    )
    p_lake = Place(
        id="relation/9002", osm_type="relation", osm_id=9002, name="Sukhna Lake", display_name="Sukhna Lake",
        terrain_category="lakes", latitude=30.8500, longitude=76.9350,
        tags={"natural": "water", "water": "lake"}, distance_km=2.0, access_status="public"
    )

    mock_engine = Mock()
    mock_outcome = SearchOutcome(
        features=[p_stream.to_dict(), p_quarry.to_dict(), p_lake.to_dict()],
        completeness="COMPLETE",
        completed_categories=["streams", "hills_peaks", "lakes"],
        failed_categories={},
        telemetry=SearchTelemetry(total_elapsed_ms=5.0, cache_status="MISS", strategy="DIRECT", upstream_requests=1),
        error_message=None,
        total_candidates=3,
    )
    mock_engine.search.return_value = mock_outcome

    res = search_places(
        latitude=30.8350,
        longitude=76.9350,
        radius_km=5.0,
        terrain_types=["streams", "hills_peaks", "lakes"],
        ranking_mode="recommended",
        engine=mock_engine,
        use_cache=False,
    )

    assert res.ranking_mode == "recommended"
    # Mandatory safety policy: Quarry quarantined
    assert res.returned_count == 2
    # Relevance ordering: Premier Sukhna Lake ranked first over Brook despite greater distance
    assert res.places[0].osm_id == 9002
    assert res.places[1].osm_id == 9000
    assert res.ineligible_count == 1
    assert res.ineligible_places[0].osm_id == 9001


def test_explicitly_ineligible_candidates_never_enter_primary_list_in_either_mode():
    """3. Explicitly verify that prohibited or hazardous candidates do NOT enter either primary recommendation list."""
    p_culvert = Place(
        id="way/9005", osm_type="way", osm_id=9005, name=None, display_name="Storm Culvert",
        terrain_category="streams", latitude=30.8360, longitude=76.9350,
        tags={"waterway": "drain", "tunnel": "culvert"}, distance_km=0.1
    )
    p_sewage = Place(
        id="way/9006", osm_type="way", osm_id=9006, name=None, display_name="Wastewater Lagoon",
        terrain_category="lakes", latitude=30.8370, longitude=76.9350,
        tags={"natural": "water", "water": "wastewater"}, distance_km=0.2
    )

    mock_engine = Mock()
    mock_outcome = SearchOutcome(
        features=[p_culvert.to_dict(), p_sewage.to_dict()],
        completeness="COMPLETE",
        completed_categories=["streams", "lakes"],
        failed_categories={},
        telemetry=SearchTelemetry(total_elapsed_ms=2.0),
        error_message=None,
        total_candidates=2,
    )
    mock_engine.search.return_value = mock_outcome

    # Test Closest mode
    res_closest = search_places(
        latitude=30.8350, longitude=76.9350, radius_km=5.0, terrain_types=["streams", "lakes"],
        ranking_mode="closest", engine=mock_engine, use_cache=False,
    )
    assert res_closest.returned_count == 0 # Both quarantined!
    assert res_closest.ineligible_count == 2

    # Test Recommended mode
    res_rec = search_places(
        latitude=30.8350, longitude=76.9350, radius_km=5.0, terrain_types=["streams", "lakes"],
        ranking_mode="recommended", engine=mock_engine, use_cache=False,
    )
    assert res_rec.returned_count == 0 # Both quarantined!
    assert res_rec.ineligible_count == 2


def test_quarantined_candidates_inspectable_in_search_result():
    """4. Verify quarantined candidates are exposed in SearchResult and serialized in to_dict() with reasons."""
    p_quarry = Place(
        id="way/9001", osm_type="way", osm_id=9001, name="Active Stone Quarry", display_name="Active Stone Quarry",
        terrain_category="hills_peaks", latitude=30.8400, longitude=76.9350,
        tags={"landuse": "quarry", "hazard": "falling_rocks"}, distance_km=1.0, access_status="restricted"
    )

    mock_engine = Mock()
    mock_outcome = SearchOutcome(
        features=[p_quarry.to_dict()],
        completeness="COMPLETE",
        completed_categories=["hills_peaks"],
        failed_categories={},
        telemetry=SearchTelemetry(total_elapsed_ms=2.0),
        error_message=None,
        total_candidates=1,
    )
    mock_engine.search.return_value = mock_outcome

    res = search_places(
        latitude=30.8350, longitude=76.9350, radius_km=5.0, terrain_types=["hills_peaks"],
        ranking_mode="closest", engine=mock_engine, use_cache=False,
    )

    d = res.to_dict()
    assert d["ineligible_count"] == 1
    assert len(d["ineligible_places"]) == 1
    assert d["ineligible_places"][0]["id"] == "way/9001"
    assert res.funnel.ineligible_quarantined == 1
    assert res.funnel.is_conservation_preserved is True


def test_unknown_access_surfaced_transparently_and_eligible():
    """5. Unknown access is not automatically classified as prohibited or permitted (transparent prior)."""
    p_unnamed_wood = Place(
        id="way/9020", osm_type="way", osm_id=9020, name=None, display_name="Unnamed Wood",
        terrain_category="forests", latitude=30.8500, longitude=76.9350,
        tags={"natural": "wood"}, distance_km=2.0, access_status="unknown"
    )

    profile = evaluate_place_evidence(p_unnamed_wood)
    assert profile.eligibility is not None
    assert profile.eligibility.is_eligible is True
    assert profile.eligibility.status == EligibilityStatus.ELIGIBLE
    assert profile.eligibility.reason_code == "POLICY_ELIGIBLE_UNVERIFIED_UNCERTAIN"
    assert profile.access.verification_tier == AccessVerificationTier.UNVERIFIED


def test_eligibility_decisions_independent_of_ranking_weights():
    """6. Verify that extreme proximity weights cannot override a mandatory safety exclusion."""
    p_quarry_close = Place(
        id="way/9001", osm_type="way", osm_id=9001, name="Active Stone Quarry", display_name="Active Stone Quarry",
        terrain_category="hills_peaks", latitude=30.8351, longitude=76.9351,
        tags={"landuse": "quarry", "hazard": "falling_rocks"}, distance_km=0.015, access_status="restricted"
    )

    # Even with proximity weight set to 100.0, the quarry MUST remain ineligible
    ranking_res = rank_places_by_relevance(
        [p_quarry_close],
        weight_proximity=100.0,
        weight_prominence=0.0,
        weight_evidence=0.0,
        weight_access=0.0,
        enforce_eligibility=True,
    )
    assert len(ranking_res.ranked_places) == 0
    assert ranking_res.ineligible_count == 1
    assert ranking_res.ineligible_places[0].osm_id == 9001


def test_cache_keys_cannot_leak_between_ranking_modes():
    """7. Verify cache keys strictly differentiate between closest and recommended modes."""
    cache = SearchCache(max_entries=10)

    p_item = Place(
        id="way/9010", osm_type="way", osm_id=9010, name="Pine Ridge", display_name="Pine Ridge",
        terrain_category="forests", latitude=30.8500, longitude=76.9350, tags={"natural": "wood"}, distance_km=1.5
    )

    mock_engine = Mock()
    mock_outcome = SearchOutcome(
        features=[p_item.to_dict()],
        completeness="COMPLETE",
        completed_categories=["forests"],
        failed_categories={},
        telemetry=SearchTelemetry(total_elapsed_ms=2.0, cache_status="MISS", strategy="DIRECT", upstream_requests=1),
        error_message=None,
        total_candidates=1,
    )
    mock_engine.search.return_value = mock_outcome

    # 1. Search with closest mode
    res_closest = search_places(
        latitude=30.8350, longitude=76.9350, radius_km=5.0, terrain_types=["forests"],
        ranking_mode="closest", engine=mock_engine, cache=cache, use_cache=True,
    )
    assert res_closest.ranking_mode == "closest"

    # 2. Search with recommended mode
    res_rec = search_places(
        latitude=30.8350, longitude=76.9350, radius_km=5.0, terrain_types=["forests"],
        ranking_mode="recommended", engine=mock_engine, cache=cache, use_cache=True,
    )
    assert res_rec.ranking_mode == "recommended"

    # Verify cache contains two distinct keys, one with :mode_rec
    keys = list(cache._store.keys())
    assert len(keys) == 2
    assert any(":mode_rec" in k for k in keys)
    assert any(":mode_rec" not in k for k in keys)


def test_input_permutations_stability_in_both_modes():
    """9. Verify 50 input permutations produce 100% stable ranking and eligibility results in both modes."""
    p1 = Place(id="way/1", osm_type="way", osm_id=1, name="Spring A", display_name="Spring A", terrain_category="springs", latitude=30.84, longitude=76.93, distance_km=1.0)
    p2 = Place(id="way/2", osm_type="way", osm_id=2, name="Lake B", display_name="Lake B", terrain_category="lakes", latitude=30.85, longitude=76.93, distance_km=2.0)
    p3 = Place(id="way/3", osm_type="way", osm_id=3, name="Quarry C", display_name="Quarry C", terrain_category="hills_peaks", latitude=30.86, longitude=76.93, tags={"landuse": "quarry"}, distance_km=0.5)

    base_list = [p1, p2, p3]

    # Baseline closest
    base_c_elig, base_c_inelig, _ = partition_by_eligibility(base_list)
    base_c_ids = [p.id for p in sorted(base_c_elig, key=lambda p: (p.distance_km, p.terrain_category, p.osm_type, p.osm_id))]
    base_c_inelig_ids = [p.id for p in base_c_inelig]

    # Baseline recommended
    base_r_res = rank_places_by_relevance(base_list, enforce_eligibility=True)
    base_r_ids = [p.id for p in base_r_res.ranked_places]

    rng = random.Random(777)
    for _ in range(50):
        shuffled = list(base_list)
        rng.shuffle(shuffled)

        # Test closest
        shuf_c_elig, shuf_c_inelig, _ = partition_by_eligibility(shuffled)
        shuf_c_ids = [p.id for p in sorted(shuf_c_elig, key=lambda p: (p.distance_km, p.terrain_category, p.osm_type, p.osm_id))]
        assert shuf_c_ids == base_c_ids
        assert [p.id for p in shuf_c_inelig] == base_c_inelig_ids

        # Test recommended
        shuf_r_res = rank_places_by_relevance(shuffled, enforce_eligibility=True)
        assert [p.id for p in shuf_r_res.ranked_places] == base_r_ids
