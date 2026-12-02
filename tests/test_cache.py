"""Unit tests for search result caching."""

from unittest.mock import MagicMock, patch
import pytest

from models.place import Place, SearchResult
from services.cache import (
    SearchCache,
    build_cache_key,
)
from services.overpass_client import OverpassClient
from services.search import search_places


def make_dummy_search_result(lat: float = 30.7333, lon: float = 76.7794) -> SearchResult:
    """Helper to generate a lightweight SearchResult for caching tests."""
    return SearchResult(
        places=[
            Place(
                id="way/1",
                osm_type="way",
                osm_id=1,
                name="Cache Lake",
                display_name="Cache Lake",
                terrain_category="lakes",
                latitude=lat,
                longitude=lon,
                distance_km=1.0,
            )
        ],
        total_found=1,
        returned_count=1,
        query_center=(lat, lon),
        radius_km=5.0,
        terrain_types=["lakes"],
        execution_time_ms=50.0,
        status="success",
    )


def test_build_cache_key_deterministic_and_normalized():
    """Verify cache keys normalize terrain sorting and coordinate precision."""
    # Differently ordered terrain types should generate identical keys
    k1 = build_cache_key(30.73331, 76.77941, 5.0, ["rivers", "lakes"], 50)
    k2 = build_cache_key(30.73332, 76.77942, 5.0, ["lakes", "rivers"], 50)
    assert k1 == k2

    # Different radius generates different key
    k3 = build_cache_key(30.7333, 76.7794, 10.0, ["lakes", "rivers"], 50)
    assert k1 != k3


def test_cache_get_set_roundtrip():
    """Verify storing and retrieving a SearchResult from SearchCache."""
    cache = SearchCache(default_ttl_seconds=60)
    key = "test_key"
    res = make_dummy_search_result()

    assert cache.get(key) is None
    cache.set(key, res)

    retrieved = cache.get(key)
    assert retrieved is not None
    assert retrieved.total_found == 1
    assert retrieved.places[0].name == "Cache Lake"
    assert any("Retrieved from local cache" in w for w in retrieved.warnings)


def test_cache_ttl_expiration():
    """Verify entries expire and return None after TTL passes."""
    cache = SearchCache(default_ttl_seconds=10)
    key = "ttl_key"
    res = make_dummy_search_result()

    with patch("time.time", return_value=1000.0):
        cache.set(key, res, ttl_seconds=5)
        assert cache.get(key) is not None

    # Fast forward beyond 5 seconds
    with patch("time.time", return_value=1006.0):
        assert cache.get(key) is None


def test_cache_capacity_eviction():
    """Verify cache respects maximum capacity constraint."""
    cache = SearchCache(default_ttl_seconds=60, max_entries=2)
    cache.set("k1", make_dummy_search_result())
    cache.set("k2", make_dummy_search_result())
    assert len(cache) == 2

    # Adding third entry triggers eviction of oldest
    cache.set("k3", make_dummy_search_result())
    assert len(cache) <= 2
    assert cache.get("k3") is not None


def test_search_places_cache_hit_avoids_network_call():
    """Verify search_places returns from cache without querying Overpass."""
    cache = SearchCache(default_ttl_seconds=60)
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "[out:json]; out;"
    mock_client.execute_query.return_value = {
        "elements": [
            {
                "type": "way",
                "id": 99,
                "center": {"lat": 30.7333, "lon": 76.7794},
                "tags": {"natural": "water", "water": "lake", "name": "Initial Lake"},
            }
        ]
    }

    # First search: queries client and populates cache
    res1 = search_places(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=5.0,
        terrain_types=["lakes"],
        limit=10,
        overpass_client=mock_client,
        cache=cache,
    )
    assert res1.status == "success"
    assert mock_client.execute_query.call_count == 1

    # Second search with identical parameters: served from cache
    res2 = search_places(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=5.0,
        terrain_types=["lakes"],
        limit=10,
        overpass_client=mock_client,
        cache=cache,
    )
    assert res2.status == "success"
    assert any("Retrieved from local cache" in w for w in res2.warnings)
    # Network call count must remain 1
    assert mock_client.execute_query.call_count == 1
