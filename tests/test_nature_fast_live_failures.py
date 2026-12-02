"""Mocked regression tests for NATURE-FAST live search resilience.

Covers:
1. Slow requests & transport socket timeout enforcement.
2. Elimination of duplicate internal retries in OverpassClient under NATURE-FAST.
3. Combined-query timeout followed by smaller staged fallback queries.
4. Partial category success returns SearchResult(status='partial') and does not discard results.
5. Total shared 30-second deadline enforcement.
6. A category timeout in staged search does not abort subsequent categories.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests

from config.terrain_tags import TERRAIN_REGISTRY
from models.place import Place, SearchResult
from nature_fast.engine import (
    NatureFastEngine,
    NormalizedSearchRequest,
    SearchOutcome,
    UpstreamError,
)
from services.nature_fast_adapter import (
    build_nature_fast_engine,
    make_transport,
    outcome_to_places,
)
from services.overpass_client import (
    OverpassClient,
    OverpassError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from services.search import search_places


def test_transport_socket_timeout_enforced():
    """Verify that OverpassClient.execute_query enforces socket timeout bounded by the timeout parameter."""
    mock_session = MagicMock(spec=requests.Session)
    client = OverpassClient(session=mock_session)

    # Mock post to return a valid 200 JSON
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"elements": []}
    mock_session.post.return_value = mock_resp

    client.execute_query("test query", timeout=7.5, max_retries=0)

    assert mock_session.post.call_count == 1
    call_kwargs = mock_session.post.call_args.kwargs
    socket_timeout = call_kwargs.get("timeout")

    # socket_timeout must be a tuple (connect_timeout, read_timeout)
    assert isinstance(socket_timeout, tuple)
    connect_to, read_to = socket_timeout
    assert connect_to + read_to <= 7.5 + 0.01
    assert connect_to <= 3.0


def test_no_internal_retries_in_overpass_client_under_nature_fast():
    """Verify that OverpassClient with max_retries=0 fails immediately without sleeping or looping."""
    mock_session = MagicMock(spec=requests.Session)
    # Simulate a timeout on socket read
    mock_session.post.side_effect = requests.exceptions.Timeout("Read timed out")

    client = OverpassClient(session=mock_session, max_retries=2)

    # When called with max_retries=0 (from NATURE-FAST), must NOT retry 2 times
    with pytest.raises(OverpassTimeoutError) as exc_info:
        client.execute_query("test query", timeout=5.0, max_retries=0)

    assert "Overpass request timed out after 5.0s" in str(exc_info.value)
    # Session post must be called exactly once
    assert mock_session.post.call_count == 1


def test_combined_query_timeout_followed_by_smaller_fallback_queries():
    """When a combined query times out, fallback executes smaller single-category queries."""
    executed_queries = []

    def mock_transport(query: str, timeout: float):
        executed_queries.append((query, timeout))
        # Combined query (containing both rivers and lakes) times out
        if "rivers" in query and "lakes" in query:
            raise UpstreamError("Combined query timed out after 10.0s", status_code=504, retryable=True)
        # Individual single-category fallback queries succeed
        if "rivers" in query:
            return {"elements": [{"type": "node", "id": 101, "lat": 30.835, "lon": 76.935, "tags": {"waterway": "river", "name": "Kalka River"}}]}
        if "lakes" in query:
            return {"elements": [{"type": "way", "id": 202, "lat": 30.835, "lon": 76.935, "tags": {"water": "lake", "name": "Kalka Lake"}}]}
        return {"elements": []}

    client = MagicMock(spec=OverpassClient)
    client.build_query.side_effect = lambda **kwargs: f"query_{','.join(sorted(kwargs.get('terrain_types', [])))}"

    engine = NatureFastEngine(
        query_builder=lambda req, cats, timeout: f"query_{','.join(sorted(cats))}",
        transport=mock_transport,
        normalizer=lambda payload, cats: [
            {"osm_type": e["type"], "osm_id": e["id"], "latitude": e["lat"], "longitude": e["lon"],
             "name": e["tags"].get("name"), "matched_categories": [cats[0]]}
            for e in payload.get("elements", [])
        ],
        valid_categories=["rivers", "lakes"],
        selector_counts={"rivers": 1, "lakes": 4},
        deadline_seconds=30.0,
        per_request_timeout_seconds=10.0,
        max_retries=1,
    )

    outcome = engine.search(lat=30.835, lon=76.935, radius_m=3000, categories=["rivers", "lakes"])

    assert outcome.completeness == "COMPLETE"
    assert outcome.telemetry.strategy == "STAGED_CATEGORY_QUERIES_FALLBACK"
    assert len(outcome.features) == 2
    # Verify fallback queries were smaller single-category queries
    categories_called = [q[0] for q in executed_queries]
    assert "query_lakes,rivers" in categories_called
    assert "query_rivers" in categories_called
    assert "query_lakes" in categories_called


def test_partial_category_success_does_not_raise_timeout_error():
    """Partial category success must return SearchResult(status='partial') and preserve found places."""
    mock_client = MagicMock(spec=OverpassClient)

    def side_effect_build(**kwargs):
        terrains = kwargs.get("terrain_types", [])
        return f"query_{','.join(sorted(terrains))}"

    mock_client.build_query.side_effect = side_effect_build

    def side_effect_execute(q: str, **kwargs):
        if "forests" in q and "rivers" in q:
            # Combined query times out
            raise OverpassTimeoutError("Overpass query timed out after 12.0s")
        if q == "query_rivers":
            # Rivers fallback query succeeds
            return {
                "elements": [
                    {
                        "type": "way",
                        "id": 555,
                        "center": {"lat": 30.835, "lon": 76.935},
                        "tags": {"waterway": "river", "name": "Recovered River Feature"},
                    }
                ]
            }
        if q == "query_forests":
            # Forests fallback query times out
            raise OverpassTimeoutError("Overpass query timed out after 12.0s")
        return {"elements": []}

    mock_client.execute_query.side_effect = side_effect_execute

    result = search_places(
        latitude=30.835,
        longitude=76.935,
        radius_km=5.0,
        terrain_types=["rivers", "forests"],
        overpass_client=mock_client,
        use_cache=False,
    )

    # Must NOT raise OverpassTimeoutError; must return valid partial result
    assert result.status == "partial"
    assert result.returned_count == 1
    assert result.places[0].name == "Recovered River Feature"
    assert any("Failed categories: forests" in w for w in result.warnings)


def test_staged_category_timeout_does_not_abort_subsequent_categories():
    """If category 1 times out in staged search, subsequent categories must still run and succeed."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.side_effect = lambda **kwargs: f"query_{','.join(sorted(kwargs.get('terrain_types', [])))}"

    called_categories = []

    def side_effect_execute(q: str, **kwargs):
        called_categories.append(q)
        if "rivers" in q:
            raise OverpassTimeoutError("Overpass timed out on rivers")
        if "lakes" in q:
            return {
                "elements": [
                    {
                        "type": "way",
                        "id": 777,
                        "center": {"lat": 30.835, "lon": 76.935},
                        "tags": {"water": "lake", "name": "Pinjore Lake"},
                    }
                ]
            }
        return {"elements": []}

    mock_client.execute_query.side_effect = side_effect_execute

    result = search_places(
        latitude=30.835,
        longitude=76.935,
        radius_km=15.0,  # 15km staged search
        terrain_types=["rivers", "lakes"],
        overpass_client=mock_client,
        use_cache=False,
    )

    # Both categories must have been attempted
    assert "query_rivers" in called_categories
    assert "query_lakes" in called_categories
    # Result must be partial with lake preserved
    assert result.status == "partial"
    assert len(result.places) == 1
    assert result.places[0].name == "Pinjore Lake"


def test_total_shared_deadline_enforcement():
    """Transport must strictly respect deadline and skip launching requests when time is exhausted."""
    now = 0.0

    def fake_clock():
        return now

    calls = []

    def mock_transport(query: str, timeout: float):
        nonlocal now
        calls.append((query, timeout))
        # The first request consumes 29.5s of the 30.0s deadline
        now += 29.5
        raise UpstreamError("Server timed out after 29.5s", status_code=504, retryable=True)

    engine = NatureFastEngine(
        query_builder=lambda req, cats, timeout: f"query_{','.join(cats)}",
        transport=mock_transport,
        normalizer=lambda p, c: [],
        valid_categories=["rivers", "lakes"],
        selector_counts={"rivers": 1, "lakes": 2},
        deadline_seconds=30.0,
        per_request_timeout_seconds=30.0,
        clock=fake_clock,
        sleep_fn=lambda s: None,
        max_retries=1,
    )

    outcome = engine.search(lat=30.835, lon=76.935, radius_m=5000, categories=["rivers", "lakes"])

    # Because remaining time is 0.5s (< 0.75s), subsequent attempts must NOT launch
    assert outcome.completeness == "FAILED"
    assert len(calls) == 1
    assert outcome.telemetry.total_elapsed_ms >= 29500.0
