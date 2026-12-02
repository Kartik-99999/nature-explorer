"""Unit tests for the end-to-end search orchestration service."""

from unittest.mock import MagicMock
import pytest

from models.place import Place, SearchResult
from services.overpass_client import (
    OverpassClient,
    OverpassError,
    OverpassTimeoutError,
)
from services.search import (
    MAX_SEARCH_LIMIT,
    search_places,
    validate_search_request,
)
from tests.fixtures.mock_overpass_responses import (
    load_sample_overpass_fixture,
    make_empty_overpass_response,
)


def test_validate_search_request_valid():
    """Verify standard valid search parameters pass validation."""
    terrains = validate_search_request(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=10.0,
        terrain_types=["rivers", "lakes"],
        limit=50,
    )
    assert terrains == ["rivers", "lakes"]


def test_validate_search_request_invalid_inputs():
    """Verify input validation catches boundary and type violations."""
    # Invalid lat/lon
    with pytest.raises(ValueError, match="Latitude 100.0 is outside valid range"):
        validate_search_request(100.0, 76.0, 10.0, ["rivers"], 10)

    # Negative radius
    with pytest.raises(ValueError, match="Search radius must be strictly positive"):
        validate_search_request(30.0, 76.0, -5.0, ["rivers"], 10)

    # Excessive radius
    with pytest.raises(ValueError, match="exceeds maximum allowed"):
        validate_search_request(30.0, 76.0, 150.0, ["rivers"], 10)

    # Empty terrains
    with pytest.raises(ValueError, match="At least one terrain type must be selected"):
        validate_search_request(30.0, 76.0, 10.0, [], 10)

    # Unknown terrain
    with pytest.raises(ValueError, match="Unknown terrain type"):
        validate_search_request(30.0, 76.0, 10.0, ["badlands_fictional"], 10)

    # Zero or negative limit
    with pytest.raises(ValueError, match="Limit must be strictly positive"):
        validate_search_request(30.0, 76.0, 10.0, ["rivers"], 0)

    # Excessive limit
    with pytest.raises(ValueError, match="exceeds maximum allowed limit"):
        validate_search_request(30.0, 76.0, 10.0, ["rivers"], MAX_SEARCH_LIMIT + 10)


def test_search_places_successful_orchestration():
    """Verify end-to-end orchestration with mocked client using sample fixture."""
    fixture = load_sample_overpass_fixture()

    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "[out:json]; out;"
    mock_client.execute_query.return_value = fixture

    # Query from Chandigarh center (30.7333, 76.7794) with 20 km radius
    result = search_places(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=20.0,
        terrain_types=["rivers", "lakes", "forests", "hills_peaks", "waterfalls"],
        limit=10,
        overpass_client=mock_client,
    )

    assert isinstance(result, SearchResult)
    assert result.status == "success"
    assert result.total_found > 0
    assert result.returned_count == len(result.places)
    assert result.radius_km == 20.0
    assert result.query_center == (30.7333, 76.7794)

    # Check deduplication: Sukhna Lake was duplicated in fixture (way 30303)
    sukhna_places = [p for p in result.places if p.id == "way/30303"]
    assert len(sukhna_places) == 1

    # Check radius filtering: Karoh Peak is ~20.3 km away; let's check distances are all <= 20.0 km
    for p in result.places:
        assert p.distance_km is not None
        assert p.distance_km <= 20.0

    # Check deterministic ordering: distance ascending
    distances = [p.distance_km for p in result.places]
    assert distances == sorted(distances)

    # Check that access is not falsely claimed as verified
    for p in result.places:
        assert p.access_status in ("public", "permissive", "restricted", "unknown")
        assert any("does not guarantee legal right of way" in w for w in p.warnings)


def test_search_places_radius_exclusion():
    """Features beyond radius_km must be excluded from places and total_found."""
    fixture = load_sample_overpass_fixture()

    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "[out:json]; out;"
    mock_client.execute_query.return_value = fixture

    # Small radius: 3 km from Chandigarh center (Sukhna Lake is ~4 km away)
    result = search_places(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=3.0,
        terrain_types=["lakes", "rivers"],
        overpass_client=mock_client,
    )

    # Sukhna Lake (~4 km) and Ghaggar (~6 km) are outside 3 km radius
    sukhna = next((p for p in result.places if p.id == "way/30303"), None)
    assert sukhna is None


def test_search_places_empty_upstream():
    """Verify empty elements payload returns status='empty' with 0 places."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "[out:json]; out;"
    mock_client.execute_query.return_value = make_empty_overpass_response()

    result = search_places(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=10.0,
        terrain_types=["beaches"],
        overpass_client=mock_client,
    )

    assert result.status == "empty"
    assert len(result.places) == 0
    assert result.total_found == 0
    assert result.returned_count == 0


def test_search_places_upstream_failure_does_not_mask_as_empty():
    """Upstream API failures must NOT be silently swallowed into empty results."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "[out:json]; out;"
    mock_client.execute_query.side_effect = OverpassTimeoutError("Gateway timed out")

    with pytest.raises(OverpassError, match="Gateway timed out"):
        search_places(
            latitude=30.7333,
            longitude=76.7794,
            radius_km=10.0,
            terrain_types=["rivers"],
            overpass_client=mock_client,
        )


def test_search_places_limit_enforcement():
    """Limit must restrict returned_count without altering total_found."""
    fixture = load_sample_overpass_fixture()

    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "[out:json]; out;"
    mock_client.execute_query.return_value = fixture

    result = search_places(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=30.0,
        terrain_types=["rivers", "lakes", "forests", "hills_peaks", "waterfalls"],
        limit=2,
        overpass_client=mock_client,
    )

    assert result.returned_count == 2
    assert len(result.places) == 2
    assert result.total_found > 2
