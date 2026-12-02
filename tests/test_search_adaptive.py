"""Unit tests for adaptive search recovery on Overpass timeouts."""

from unittest.mock import MagicMock
import pytest

from services.cache import SearchCache
from services.overpass_client import (
    OverpassClient,
    OverpassTimeoutError,
)
from services.search import search_places


def test_adaptive_search_recovers_partial_results():
    """When combined query times out on multi-terrain search, recover available categories."""
    mock_client = MagicMock(spec=OverpassClient)

    def mock_build_query(**kwargs):
        terrains = kwargs.get("terrain_types", [])
        if len(terrains) > 1:
            return "query_combined"
        return f"query_{terrains[0]}"

    mock_client.build_query.side_effect = mock_build_query

    # Combined query times out
    # Individual query for 'rivers' succeeds
    # Individual query for 'forests' times out
    def side_effect_execute(q: str):
        if q == "query_combined":
            raise OverpassTimeoutError("Combined query timed out")
        elif q == "query_rivers":
            return {
                "elements": [
                    {
                        "type": "way",
                        "id": 101,
                        "center": {"lat": 30.73, "lon": 76.77},
                        "tags": {"waterway": "river", "name": "Recovered River"},
                    }
                ]
            }
        elif q == "query_forests":
            raise OverpassTimeoutError("Timeout on forests")
        return {"elements": []}

    mock_client.execute_query.side_effect = side_effect_execute
    dummy_cache = SearchCache()

    res = search_places(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=10.0,
        terrain_types=["rivers", "forests"],
        overpass_client=mock_client,
        cache=dummy_cache,
    )

    # Status must be partial
    assert res.status == "partial"
    assert res.total_found == 1
    assert res.places[0].name == "Recovered River"
    # Warnings explain which terrain failed
    assert any("Failed categories: forests" in w for w in res.warnings)


def test_adaptive_search_all_individual_categories_fail_raises():
    """If combined query and all individual recovery queries time out, raise OverpassTimeoutError."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "query"
    mock_client.execute_query.side_effect = OverpassTimeoutError("Persistent timeout")
    dummy_cache = SearchCache()

    with pytest.raises(OverpassTimeoutError):
        search_places(
            latitude=30.7333,
            longitude=76.7794,
            radius_km=10.0,
            terrain_types=["rivers", "forests"],
            overpass_client=mock_client,
            cache=dummy_cache,
        )


def test_single_terrain_timeout_raises_immediately():
    """If only 1 terrain is selected, timeout raises without attempting redundant recovery."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "query"
    mock_client.execute_query.side_effect = OverpassTimeoutError("Single terrain timeout")
    dummy_cache = SearchCache()

    with pytest.raises(OverpassTimeoutError):
        search_places(
            latitude=30.7333,
            longitude=76.7794,
            radius_km=5.0,
            terrain_types=["lakes"],
            overpass_client=mock_client,
            cache=dummy_cache,
        )

    # Only 1 query executed
    assert mock_client.execute_query.call_count == 1
