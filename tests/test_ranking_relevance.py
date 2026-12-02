"""Tests for the Nature Explorer multi-factor relevance ranking engine.

Verifies:
- Proximity half-decay curve calculations.
- Prominence, evidence certainty, and accessibility factor contributions.
- Rejection/demotion of restricted or artificial utility candidates.
- 100% input-order permutation stability.
- Deterministic multi-attribute tie-breaking.
- Search pipeline integration and backward-compatible feature flag preservation.
"""

from __future__ import annotations

import random
from typing import Dict, List
from unittest.mock import MagicMock

import pytest

from models.place import Place, SearchResult
from services.cache import SearchCache
from services.ranking import (
    calculate_proximity_score,
    compute_place_relevance,
    rank_places_by_relevance,
)
from services.search import search_places


def _make_place(
    id: str,
    name: str = None,
    terrain_category: str = "streams",
    tags: Dict[str, str] = None,
    distance_km: float = 1.0,
    access_status: str = "unknown",
) -> Place:
    osm_type, osm_id_str = id.split("/")
    return Place(
        id=id,
        osm_type=osm_type,
        osm_id=int(osm_id_str),
        name=name,
        display_name=name or f"Unnamed {terrain_category.capitalize()}",
        terrain_category=terrain_category,
        latitude=30.8,
        longitude=76.9,
        tags=tags or {},
        distance_km=distance_km,
        access_status=access_status,
    )


def test_proximity_half_decay_function():
    # d = 0.0 -> 1.0
    assert calculate_proximity_score(0.0, 3.0) == 1.0

    # d = d0 -> 0.5
    assert calculate_proximity_score(3.0, 3.0) == 0.5

    # d = 2*d0 -> 1/3 ~ 0.3333
    assert abs(calculate_proximity_score(6.0, 3.0) - (1.0 / 3.0)) < 1e-4

    # Monotonic decrease
    assert calculate_proximity_score(1.0, 3.0) > calculate_proximity_score(2.0, 3.0)
    assert calculate_proximity_score(5.0, 3.0) > calculate_proximity_score(10.0, 3.0)

    # Edge cases
    assert calculate_proximity_score(None, 3.0) == 0.0
    assert calculate_proximity_score(-1.0, 3.0) == 0.0


def test_premier_lake_outranks_closer_drainage_ditch():
    # Ditch at 0.4 km
    ditch = _make_place(
        id="way/101",
        name=None,
        terrain_category="streams",
        tags={"waterway": "drain"},
        distance_km=0.40,
    )
    # Premier lake at 1.8 km
    lake = _make_place(
        id="relation/102",
        name="Kaushalya Lake",
        terrain_category="lakes",
        tags={
            "natural": "water",
            "water": "lake",
            "name": "Kaushalya Lake",
            "access": "public",
        },
        distance_km=1.80,
    )

    res = rank_places_by_relevance([ditch, lake])
    # Premier lake should be ranked #1
    assert res.ranked_places[0].id == "relation/102"
    # Ditch is gated out by eligibility policy into quarantined ineligible_places
    assert res.ineligible_count == 1
    assert res.ineligible_places[0].id == "way/101"
    assert res.scores[lake.id] > res.scores[ditch.id]


def test_restricted_site_penalized_heavily():
    # Restricted quarry pond at 0.5 km
    restricted_pond = _make_place(
        id="way/201",
        name="Quarry Settling Basin",
        terrain_category="lakes",
        tags={
            "natural": "water",
            "landuse": "quarry",
            "access": "private",
        },
        distance_km=0.50,
        access_status="restricted",
    )
    # Unverified rural pond at 2.0 km
    rural_pond = _make_place(
        id="way/202",
        name=None,
        terrain_category="ponds",
        tags={"natural": "water", "water": "pond"},
        distance_km=2.00,
        access_status="unknown",
    )

    res = rank_places_by_relevance([restricted_pond, rural_pond])
    # Rural pond should outrank restricted quarry pond in recommended list
    assert res.ranked_places[0].id == "way/202"
    # Restricted quarry pond is strictly gated out into quarantined ineligible_places
    assert res.ineligible_count == 1
    assert res.ineligible_places[0].id == "way/201"
    # Restricted site should receive negative or severely depressed access score
    assert res.breakdowns[restricted_pond.id].access_score < 0.0


def test_input_order_permutation_stability():
    # Generate 10 mixed candidates
    places = [
        _make_place(f"way/{i}", f"Place {i}", "forests", {"natural": "wood"}, distance_km=float(i) * 0.5)
        for i in range(1, 11)
    ]
    base_res = rank_places_by_relevance(places)
    base_ids = [p.id for p in base_res.ranked_places]

    rng = random.Random(1337)
    for _ in range(25):
        shuffled = list(places)
        rng.shuffle(shuffled)
        shuffled_res = rank_places_by_relevance(shuffled)
        shuffled_ids = [p.id for p in shuffled_res.ranked_places]
        assert shuffled_ids == base_ids, "Ranking must be strictly input-order invariant"


def test_deterministic_tie_breaking_identical_scores():
    # Two candidates with identical properties except osm_id
    p1 = _make_place("way/100", "Identical Park", "forests", {"natural": "wood"}, distance_km=1.0)
    p2 = _make_place("way/200", "Identical Park", "forests", {"natural": "wood"}, distance_km=1.0)

    res1 = rank_places_by_relevance([p1, p2])
    res2 = rank_places_by_relevance([p2, p1])

    # Tie-breaking by OSM id ascending should yield p1 before p2 regardless of input order
    assert [p.id for p in res1.ranked_places] == ["way/100", "way/200"]
    assert [p.id for p in res2.ranked_places] == ["way/100", "way/200"]


def test_search_places_relevance_ranking_toggle(monkeypatch):
    from nature_fast.engine import NatureFastEngine, SearchOutcome, SearchTelemetry

    p1_ditch = _make_place("way/1", None, "streams", {"waterway": "drain"}, distance_km=0.3)
    p2_stream = _make_place("way/2", None, "streams", {"waterway": "stream"}, distance_km=0.5)
    p3_lake = _make_place(
        "relation/3",
        "Scenic Lake",
        "lakes",
        {"natural": "water", "water": "lake", "access": "public"},
        distance_km=2.0,
    )

    fake_features = [
        # Ditch (artificial utility -> quarantined)
        {
            "id": "way/1",
            "osm_type": "way",
            "lat": 30.801,
            "lon": 76.901,
            "category": "streams",
            "tags": {"waterway": "drain"},
            "distance_m": 300,
            "_place": p1_ditch,
        },
        # Stream (eligible modest feature at 500m)
        {
            "id": "way/2",
            "osm_type": "way",
            "lat": 30.803,
            "lon": 76.903,
            "category": "streams",
            "tags": {"waterway": "stream"},
            "distance_m": 500,
            "_place": p2_stream,
        },
        # Lake (eligible premier destination at 2000m)
        {
            "id": "relation/3",
            "osm_type": "relation",
            "lat": 30.815,
            "lon": 76.915,
            "category": "lakes",
            "tags": {"natural": "water", "water": "lake", "name": "Scenic Lake", "access": "public"},
            "distance_m": 2000,
            "_place": p3_lake,
        },
    ]

    mock_engine = MagicMock(spec=NatureFastEngine)
    mock_engine.cache = MagicMock()
    mock_engine.cache._l1 = {}
    mock_engine.cache._l2 = {}
    mock_engine.search.return_value = SearchOutcome(
        features=fake_features,
        completeness="COMPLETE",
        completed_categories=["streams", "lakes"],
        failed_categories={},
        total_candidates=3,
        telemetry=SearchTelemetry(total_elapsed_ms=10.0),
    )

    # 1. When relevance ranking is DISABLED (closest-first mode):
    # Stream at 500m should be first among eligible candidates due to distance ordering,
    # while Ditch is quarantined by the mandatory eligibility policy
    res_legacy = search_places(
        latitude=30.8,
        longitude=76.9,
        radius_km=5.0,
        terrain_types=["streams", "lakes"],
        engine=mock_engine,
        use_cache=False,
        enable_relevance_ranking=False,
    )
    assert res_legacy.returned_count == 2
    assert res_legacy.places[0].id == "way/2"  # Stream (500m < 2000m)
    assert res_legacy.places[1].id == "relation/3"  # Lake (2000m)
    assert res_legacy.ineligible_count == 1
    assert res_legacy.ineligible_places[0].id == "way/1"

    # 2. When relevance ranking is ENABLED:
    # Scenic Lake should be ranked first due to multi-factor relevance,
    # and Ditch is segregated into quarantined ineligible_places
    res_relevance = search_places(
        latitude=30.8,
        longitude=76.9,
        radius_km=5.0,
        terrain_types=["streams", "lakes"],
        engine=mock_engine,
        use_cache=False,
        enable_relevance_ranking=True,
    )
    assert res_relevance.returned_count == 2
    assert res_relevance.places[0].id == "relation/3"  # Lake promoted by relevance
    assert res_relevance.places[1].id == "way/2"  # Stream
    assert res_relevance.ineligible_count == 1
    assert res_relevance.ineligible_places[0].id == "way/1"


def test_cache_key_differentiation_for_relevance():
    cache = SearchCache(default_ttl_seconds=60, max_entries=10)
    mock_engine = MagicMock()
    mock_engine.cache = MagicMock()
    mock_engine.cache._l1 = {}
    mock_engine.cache._l2 = {}

    from nature_fast.engine import SearchOutcome, SearchTelemetry

    mock_engine.search.return_value = SearchOutcome(
        features=[],
        completeness="COMPLETE",
        completed_categories=["lakes"],
        failed_categories={},
        total_candidates=0,
        telemetry=SearchTelemetry(total_elapsed_ms=5.0),
    )

    res_off = search_places(
        latitude=30.8,
        longitude=76.9,
        radius_km=5.0,
        terrain_types=["lakes"],
        cache=cache,
        engine=mock_engine,
        enable_relevance_ranking=False,
    )
    res_on = search_places(
        latitude=30.8,
        longitude=76.9,
        radius_km=5.0,
        terrain_types=["lakes"],
        cache=cache,
        engine=mock_engine,
        enable_relevance_ranking=True,
    )

    # Cache should contain two distinct keys
    assert len(cache._store) == 2
    keys = list(cache._store.keys())
    assert any(k.endswith(":mode_rec") for k in keys)
    assert any(not k.endswith(":mode_rec") for k in keys)
