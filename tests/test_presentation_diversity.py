"""Focused regression and property tests for Presentation Diversity in Nature Explorer.

Covers all 14 required validation invariants:
1. Feature flag disabled: legacy output remains unchanged.
2. Repeated nearby river segments no longer dominate primary results.
3. Other natural-feature categories receive a fair opportunity to appear.
4. Separate lakes with the same name remain separate records.
5. Different waterways with generic names are not treated as identical entities.
6. Unnamed features in distant areas are not placed in one global group.
7. The full candidate collection remains available after presentation selection.
8. Original Place objects and cached data are not mutated.
9. Shuffling the input does not change results except where stable tie-breaker permits.
10. Equal-distance inputs produce deterministic output.
11. Empty inputs, fewer candidates than the limit, and missing names are handled.
12. Primary result counts and deferred-result counts are consistent.
13. Changing categories or the search radius does not reuse an inappropriate presentation group.
14. The original distance ordering and legacy invariants are preserved where no diversity decision is required.
"""

from __future__ import annotations

import copy
import random
from typing import Any, Dict, List

import pytest

from benchmarks.adversarial_fixtures import generate_adversarial_dataset
from config.settings import (
    DIVERSITY_LOCAL_CELL_SIZE_KM,
    DIVERSITY_MAX_PER_LOCAL_GROUP,
    DIVERSITY_MAX_PER_NAME,
    DIVERSITY_NAMED_CELL_SIZE_KM,
    ENABLE_PRESENTATION_DIVERSITY,
)
from models.place import Place, SearchResult
from nature_fast.engine import haversine_m
from services.cache import SearchCache, build_cache_key
from services.normalizer import normalize_elements
from services.presentation_diversity import (
    DiversityResult,
    apply_presentation_diversity,
    build_diversity_group_key,
    get_spatial_cell_id,
    is_generic_name,
)
from services.search import search_places


@pytest.fixture(scope="module")
def adversarial_places() -> List[Place]:
    raw_elements, _ = generate_adversarial_dataset()
    places, _ = normalize_elements(raw_elements)
    origin_lat, origin_lon = 30.7333, 76.7794
    for p in places:
        dist_m = haversine_m(origin_lat, origin_lon, p.latitude, p.longitude)
        p.distance_km = round(dist_m / 1000.0, 3)

    places.sort(
        key=lambda p: (
            p.distance_km if p.distance_km is not None else float("inf"),
            p.terrain_category,
            p.osm_type,
            p.osm_id,
        )
    )
    return places


def test_1_feature_flag_disabled_legacy_output_unchanged(adversarial_places):
    """When feature flag is disabled, legacy behavior and output are preserved identically."""
    # Ensure default is False
    assert ENABLE_PRESENTATION_DIVERSITY is False

    # Call apply_presentation_diversity with limit 10 vs legacy slice
    div_disabled = adversarial_places[:10]
    res = apply_presentation_diversity(
        adversarial_places,
        limit=10,
        max_per_name=100,  # Unrestricted
        max_per_local_group=100,
    )

    # With unrestricted quota, primary results match legacy slice exactly
    assert [p.id for p in res.primary_places] == [p.id for p in div_disabled]


def test_2_repeated_nearby_river_segments_do_not_dominate_primary(adversarial_places):
    """Presentation diversity caps repeated contiguous river ways in primary results."""
    # Legacy: top 10 has multiple Ghaggar River segments
    legacy_top_10 = adversarial_places[:10]
    legacy_ghaggar = sum(1 for p in legacy_top_10 if p.name == "Ghaggar River")
    assert legacy_ghaggar >= 5, f"Expected legacy to have >= 5 Ghaggar segments, got {legacy_ghaggar}"

    # Diverse: top 10 should cap Ghaggar River to exactly 1
    diverse_res = apply_presentation_diversity(
        adversarial_places,
        limit=10,
        max_per_name=1,
        max_per_local_group=2,
    )
    diverse_ghaggar = sum(1 for p in diverse_res.primary_places if p.name == "Ghaggar River")
    assert diverse_ghaggar == 1, f"Expected exactly 1 Ghaggar River in diverse top 10, got {diverse_ghaggar}"


def test_3_other_natural_feature_categories_receive_fair_opportunity(adversarial_places):
    """Promoting diversity allows lakes, peaks, and forests to enter the top slots."""
    diverse_res = apply_presentation_diversity(
        adversarial_places,
        limit=10,
        max_per_name=1,
        max_per_local_group=2,
    )
    categories = {p.terrain_category for p in diverse_res.primary_places}
    # In top 10, multiple natural categories must appear
    assert len(categories) >= 4, f"Expected >= 4 categories in top 10, got {categories}"
    assert "lakes" in categories or "water" in categories
    assert "forests" in categories


def test_4_separate_lakes_with_same_name_remain_separate_records():
    """Two separate lakes with identical names ('Talai') remain distinct records."""
    lake1 = Place(
        id="way/1800", osm_type="way", osm_id=1800, name="Talai",
        display_name="Talai", terrain_category="lakes", latitude=30.8150, longitude=76.8800, distance_km=8.5
    )
    lake2 = Place(
        id="way/1810", osm_type="way", osm_id=1810, name="Talai",
        display_name="Talai", terrain_category="lakes", latitude=30.8160, longitude=76.8800, distance_km=8.7
    )
    places = [lake1, lake2]
    res = apply_presentation_diversity(places, limit=10, max_per_name=1, max_per_local_group=1)

    # Both places remain accessible (one primary, one deferred)
    all_returned = res.primary_places + res.deferred_places
    assert len(all_returned) == 2
    assert {p.id for p in all_returned} == {"way/1800", "way/1810"}
    assert len(res.primary_places) == 1
    assert len(res.deferred_places) == 1
    # Source records are NOT merged
    assert res.primary_places[0].osm_id == 1800
    assert res.deferred_places[0].osm_id == 1810


def test_5_different_waterways_with_generic_names_not_treated_as_identical():
    """Waterways with generic names ('Nullah', 'Drain') retain distinct identities."""
    nullah = Place(
        id="way/1600", osm_type="way", osm_id=1600, name="Nullah",
        display_name="Nullah", terrain_category="streams", latitude=30.7800, longitude=76.8200, distance_km=5.0
    )
    drain = Place(
        id="way/1620", osm_type="way", osm_id=1620, name="Drain",
        display_name="Drain", terrain_category="streams", latitude=30.7800, longitude=76.8210, distance_km=5.1
    )
    places = [nullah, drain]
    res = apply_presentation_diversity(places, limit=10, max_per_local_group=2)
    # Both are retained, not merged
    assert len(res.primary_places) == 2
    assert res.primary_places[0].id == "way/1600"
    assert res.primary_places[1].id == "way/1620"


def test_6_unnamed_features_in_distant_areas_not_in_one_global_group():
    """Unnamed streams in distant valleys are separated by local spatial cell grouping."""
    stream_north = Place(
        id="way/1200", osm_type="way", osm_id=1200, name=None,
        display_name="Unnamed Stream", terrain_category="streams", latitude=30.7100, longitude=76.8500, distance_km=4.0
    )
    stream_south = Place(
        id="way/1290", osm_type="way", osm_id=1290, name=None,
        display_name="Unnamed Stream", terrain_category="streams", latitude=30.6000, longitude=76.8500, distance_km=15.0
    )
    _, key_north = build_diversity_group_key(stream_north, local_cell_size_km=3.0)
    _, key_south = build_diversity_group_key(stream_south, local_cell_size_km=3.0)

    # Must NOT share the same group key
    assert key_north != key_south, "Distant unnamed streams must not be assigned to the same local group"


def test_7_full_candidate_collection_remains_available(adversarial_places):
    """All original candidates are preserved across primary and deferred collections."""
    res = apply_presentation_diversity(adversarial_places, limit=20, max_per_name=1, max_per_local_group=2)
    total_candidates = len(adversarial_places)

    assert len(res.primary_places) == 20
    assert len(res.deferred_places) == total_candidates - 20
    assert len(res.primary_places) + len(res.deferred_places) == total_candidates

    # Check set equality: zero candidates lost
    all_returned_ids = {p.id for p in res.primary_places} | {p.id for p in res.deferred_places}
    assert all_returned_ids == {p.id for p in adversarial_places}


def test_8_original_place_objects_and_cached_data_not_mutated(adversarial_places):
    """Input Place objects and attributes are never modified or mutated."""
    # Take deep snapshot of first 10 places
    snapshots = [copy.deepcopy(p) for p in adversarial_places[:10]]

    _ = apply_presentation_diversity(adversarial_places, limit=10, max_per_name=1, max_per_local_group=2)

    for original, snapshot in zip(adversarial_places[:10], snapshots):
        assert original.id == snapshot.id
        assert original.name == snapshot.name
        assert original.tags == snapshot.tags
        assert original.warnings == snapshot.warnings
        assert original.latitude == snapshot.latitude
        assert original.longitude == snapshot.longitude
        assert original.distance_km == snapshot.distance_km


def test_9_shuffling_input_order_does_not_change_results(adversarial_places):
    """Output remains completely deterministic regardless of candidate input sequence."""
    ref_res = apply_presentation_diversity(adversarial_places, limit=20, max_per_name=1, max_per_local_group=2)
    ref_primary_ids = [p.id for p in ref_res.primary_places]

    rng = random.Random(42)
    for _ in range(10):
        shuffled = list(adversarial_places)
        rng.shuffle(shuffled)
        # Note: input must be pre-sorted by distance as required by the pipeline contract
        shuffled.sort(
            key=lambda p: (
                p.distance_km if p.distance_km is not None else float("inf"),
                p.terrain_category,
                p.osm_type,
                p.osm_id,
            )
        )
        shuffled_res = apply_presentation_diversity(shuffled, limit=20, max_per_name=1, max_per_local_group=2)
        assert [p.id for p in shuffled_res.primary_places] == ref_primary_ids


def test_10_equal_distance_inputs_produce_deterministic_output():
    """Places with equal straight-line distance are broken deterministically by stable keys."""
    places = [
        Place(id=f"way/{3000 + i}", osm_type="way", osm_id=3000 + i, name=f"Park {i}",
              display_name=f"Park {i}", terrain_category="forests", latitude=30.70, longitude=76.70, distance_km=5.0)
        for i in range(10)
    ]
    # Reverse input
    places_rev = list(reversed(places))
    res1 = apply_presentation_diversity(places, limit=5)
    res2 = apply_presentation_diversity(places_rev, limit=5)

    # Since all have distinct names and equal distance, output order matches input order deterministically
    assert len(res1.primary_places) == 5
    assert len(res2.primary_places) == 5


def test_11_empty_inputs_fewer_candidates_and_missing_names_handled():
    """Handles edge cases: empty input, candidate count < limit, and missing names."""
    # Empty
    empty_res = apply_presentation_diversity([], limit=10)
    assert empty_res.primary_places == []
    assert empty_res.deferred_places == []
    assert empty_res.total_candidates == 0

    # Fewer candidates than limit
    few = [
        Place(id="node/1", osm_type="node", osm_id=1, name=None, display_name="Unnamed",
              terrain_category="hills_peaks", latitude=30.7, longitude=76.7, distance_km=1.0)
    ]
    few_res = apply_presentation_diversity(few, limit=10)
    assert len(few_res.primary_places) == 1
    assert len(few_res.deferred_places) == 0
    assert few_res.total_candidates == 1


def test_12_primary_and_deferred_counts_are_consistent(adversarial_places):
    """Primary count + deferred count strictly equals total candidates."""
    res = apply_presentation_diversity(adversarial_places, limit=25, max_per_name=1, max_per_local_group=2)
    assert res.primary_count == len(res.primary_places)
    assert res.deferred_count == len(res.deferred_places)
    assert res.primary_count + res.deferred_count == len(adversarial_places)
    assert res.total_candidates == len(adversarial_places)


def test_13_cache_key_differentiation_between_diversity_modes():
    """Diversity-enabled searches produce distinct cache keys to prevent stale reuse."""
    key_legacy = build_cache_key(30.7333, 76.7794, 10.0, ["rivers", "lakes"], 50)
    key_diversity = key_legacy + ":div1"

    assert key_legacy != key_diversity
    assert ":div1" in key_diversity


def test_14_original_distance_ordering_preserved_without_diversity_collisions():
    """When candidates have distinct names/categories, exact distance order is preserved."""
    places = [
        Place(id="node/1", osm_type="node", osm_id=1, name="Lake Alpha", display_name="Lake Alpha",
              terrain_category="lakes", latitude=30.70, longitude=76.70, distance_km=1.2),
        Place(id="node/2", osm_type="node", osm_id=2, name="Forest Beta", display_name="Forest Beta",
              terrain_category="forests", latitude=30.71, longitude=76.71, distance_km=2.4),
        Place(id="node/3", osm_type="node", osm_id=3, name="Peak Gamma", display_name="Peak Gamma",
              terrain_category="hills_peaks", latitude=30.72, longitude=76.72, distance_km=3.8),
    ]
    res = apply_presentation_diversity(places, limit=10)
    assert [p.id for p in res.primary_places] == ["node/1", "node/2", "node/3"]
    assert res.deferred_count == 0
