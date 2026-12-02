"""Unit and integration tests for the Nature Explorer NATURE-FAST adapter."""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

from models.place import Place, SearchResult
from nature_fast.engine import (
    NatureFastEngine,
    NormalizedSearchRequest,
    SearchOutcome,
    SearchTelemetry,
    UpstreamError,
)
from services.nature_fast_adapter import (
    DuckResponse,
    build_nature_fast_engine,
    make_normalizer,
    make_query_builder,
    make_transport,
    outcome_to_places,
)
from services.overpass_client import (
    OverpassClient,
    OverpassError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from services.search import search_places


def test_make_query_builder_converts_metres_to_km():
    """Verify query builder adapter converts metres to km and passes timeout."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "query_ql"

    qb = make_query_builder(mock_client)
    req = NormalizedSearchRequest.create(30.7333, 76.7794, 15000, ["lakes", "rivers"])

    result_ql = qb(req, ["lakes"], 11)
    assert result_ql == "query_ql"
    mock_client.build_query.assert_called_once_with(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=15.0,
        terrain_types=["lakes"],
        timeout_sec=11,
    )


def test_make_transport_translates_typed_overpass_errors():
    """Verify transport adapter maps Overpass exceptions to UpstreamError with correct status codes."""
    mock_client = MagicMock(spec=OverpassClient)
    transport = make_transport(mock_client)

    # 1. Timeout error -> 504 retryable
    mock_client.execute_query.side_effect = OverpassTimeoutError("Socket timeout")
    with pytest.raises(UpstreamError) as exc_info:
        transport("query", 10.0)
    assert exc_info.value.status_code == 504
    assert exc_info.value.retryable is True

    # 2. Rate limit error -> 429 retryable
    mock_client.execute_query.side_effect = OverpassRateLimitError("Too Many Requests")
    with pytest.raises(UpstreamError) as exc_info:
        transport("query", 10.0)
    assert exc_info.value.status_code == 429
    assert exc_info.value.retryable is True

    # 3. Bad request error -> 400 not retryable, stop search
    mock_client.execute_query.side_effect = OverpassQueryError("Syntax error at line 1")
    with pytest.raises(UpstreamError) as exc_info:
        transport("query", 10.0)
    assert exc_info.value.status_code == 400
    assert exc_info.value.retryable is False
    assert exc_info.value.stop_search is True


def test_make_normalizer_attaches_matched_categories():
    """Verify normalizer adapter attaches matched_categories from tag inference."""
    normalizer = make_normalizer()
    payload = {
        "elements": [
            {
                "type": "way",
                "id": 101,
                "center": {"lat": 30.74, "lon": 76.81},
                "tags": {
                    "natural": "water",
                    "water": "lake",
                    "name": "Sukhna Lake",
                },
            }
        ]
    }

    features = normalizer(payload, ["lakes"])
    assert len(features) == 1
    feat = features[0]
    assert feat["name"] == "Sukhna Lake"
    assert "lakes" in feat["matched_categories"]
    assert "_place" in feat
    assert isinstance(feat["_place"], Place)


def test_outcome_to_places_roundtrip():
    """Verify outcome_to_places recovers Place instances with updated distances."""
    sample_place = Place(
        id="way/101",
        osm_type="way",
        osm_id=101,
        name="Test Lake",
        display_name="Test Lake",
        terrain_category="lakes",
        latitude=30.74,
        longitude=76.81,
    )
    feature = sample_place.to_dict()
    feature["_place"] = sample_place
    feature["distance_m"] = 2500.0

    places = outcome_to_places([feature])
    assert len(places) == 1
    p = places[0]
    assert p.id == "way/101"
    assert p.distance_km == 2.5


def test_outcome_to_places_immutability_and_isolation():
    """Verify outcome_to_places decouples Place from cached template to prevent cross-search corruption."""
    sample_place = Place(
        id="node/202",
        osm_type="node",
        osm_id=202,
        name="Source Lake",
        display_name="Source Lake",
        terrain_category="lakes",
        latitude=30.74,
        longitude=76.81,
        tags={"natural": "water"},
        distance_km=1.0,
        warnings=["initial_warning"],
    )
    feature = sample_place.to_dict()
    feature["_place"] = sample_place
    feature["distance_m"] = 8000.0

    places = outcome_to_places([feature])
    p = places[0]

    # Verify decoupling: instance must be new, and original must NOT be mutated
    assert p is not sample_place
    assert p.distance_km == 8.0
    assert sample_place.distance_km == 1.0  # Original distance preserved

    # Mutating returned object must not mutate original template
    p.tags["mutated"] = "true"
    p.warnings.append("mutated_warning")
    assert "mutated" not in sample_place.tags
    assert "mutated_warning" not in sample_place.warnings


def test_search_places_l2_category_cache_reuse():
    """Verify L2 cache reuses larger radius cached results for subsequent smaller radius queries."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "query"
    # Return lake element at ~2 km from center (30.7333, 76.7794)
    mock_client.execute_query.return_value = {
        "elements": [
            {
                "type": "node",
                "id": 555,
                "lat": 30.7400,
                "lon": 76.7800,
                "tags": {"natural": "water", "water": "lake", "name": "Nearby Lake"},
            }
        ]
    }

    engine = build_nature_fast_engine(client=mock_client)

    # Search 1: 15 km radius
    res1 = search_places(30.7333, 76.7794, 15.0, ["lakes"], engine=engine)
    assert res1.status == "success"
    assert len(res1.places) == 1
    assert mock_client.execute_query.call_count == 1

    # Search 2: 10 km radius for same center and category
    res2 = search_places(30.7333, 76.7794, 10.0, ["lakes"], engine=engine)
    assert res2.status == "success"
    assert len(res2.places) == 1
    # Query must NOT hit upstream transport again (L2 category cache hit)
    assert mock_client.execute_query.call_count == 1
    assert res2.telemetry is not None
    assert res2.telemetry.get("cache_status") in ("CATEGORY_HIT", "EXACT_HIT")


def test_search_places_circuit_breaker_trips_on_consecutive_failures():
    """Verify circuit breaker opens after consecutive failures and skips upstream calls."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "query"
    mock_client.execute_query.side_effect = OverpassTimeoutError("Gateway timeout")

    # Engine with threshold=3
    engine = build_nature_fast_engine(client=mock_client, circuit_failure_threshold=3)

    for i in range(3):
        with pytest.raises(OverpassTimeoutError):
            search_places(30.7333, 76.7794, 5.0, ["lakes"], engine=engine, use_cache=False)

    # Breaker should now be OPEN
    assert engine.breaker.state == "OPEN"

    # Next search must fail fast under breaker without invoking execute_query
    call_count_before = mock_client.execute_query.call_count
    with pytest.raises(OverpassError, match="Circuit breaker"):
        search_places(30.7333, 76.7794, 5.0, ["rivers"], engine=engine, use_cache=False)

    assert mock_client.execute_query.call_count == call_count_before
