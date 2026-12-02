"""Unit tests for the geocoding service."""

from unittest.mock import MagicMock, patch
import pytest
import requests

from services.geocoding import (
    GeocodingError,
    clear_geocode_cache,
    parse_coordinate_string,
    resolve_location,
)


@pytest.fixture(autouse=True)
def clean_cache():
    """Ensure clean geocode cache before and after each test."""
    clear_geocode_cache()
    yield
    clear_geocode_cache()


def test_parse_coordinate_string_standard():
    """Verify standard comma-separated coordinate strings parse correctly."""
    assert parse_coordinate_string("30.7333, 76.7794") == (30.7333, 76.7794)
    assert parse_coordinate_string("30.7333, -76.7794") == (30.7333, -76.7794)
    assert parse_coordinate_string("-33.8688, 151.2093") == (-33.8688, 151.2093)
    assert parse_coordinate_string("(30.7425, 76.8183)") == (30.7425, 76.8183)


def test_parse_coordinate_string_cardinal_directions():
    """Verify cardinal direction suffixes (N, S, E, W) parse correctly."""
    assert parse_coordinate_string("30.7333N, 76.7794E") == (30.7333, 76.7794)
    assert parse_coordinate_string("30.7333S, 76.7794W") == (-30.7333, -76.7794)
    # Swapped lon, lat order when explicit E/W and N/S are provided
    assert parse_coordinate_string("76.7794E, 30.7333N") == (30.7333, 76.7794)


def test_parse_coordinate_string_invalid():
    """Invalid coordinate strings or out-of-range values return None."""
    assert parse_coordinate_string("") is None
    assert parse_coordinate_string("Chandigarh") is None
    assert parse_coordinate_string("Sector 17, Chandigarh") is None
    # Latitude > 90
    assert parse_coordinate_string("95.0, 76.0") is None
    # Longitude > 180
    assert parse_coordinate_string("30.0, 185.0") is None


def test_resolve_location_direct_coordinates_no_network():
    """Direct coordinate input must resolve immediately without calling external HTTP API."""
    mock_session = MagicMock()

    lat, lon, label = resolve_location("30.7333, 76.7794", session=mock_session)
    assert lat == 30.7333
    assert lon == 76.7794
    assert "Coordinates" in label
    # Ensure network session was NOT touched
    mock_session.get.assert_not_called()


def test_resolve_location_place_name_with_nominatim_mock():
    """Place names query Nominatim and return parsed coordinates."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = [
        {
            "lat": "30.7333",
            "lon": "76.7794",
            "display_name": "Chandigarh, India",
        }
    ]
    mock_session.get.return_value = mock_response

    lat, lon, label = resolve_location("Chandigarh", session=mock_session)
    assert lat == 30.7333
    assert lon == 76.7794
    assert label == "Chandigarh, India"
    mock_session.get.assert_called_once()


def test_resolve_location_caching():
    """Subsequent lookups of the same place must use in-memory cache without repeating HTTP call."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = [
        {"lat": "31.1048", "lon": "77.1734", "display_name": "Shimla, HP, India"}
    ]
    mock_session.get.return_value = mock_response

    # First call - queries network
    resolve_location("Shimla", session=mock_session)
    assert mock_session.get.call_count == 1

    # Second call (case-insensitive) - uses cache
    lat, lon, label = resolve_location("shimla", session=mock_session)
    assert lat == 31.1048
    assert lon == 77.1734
    assert mock_session.get.call_count == 1


def test_resolve_location_empty_query():
    """Empty location string raises GeocodingError."""
    with pytest.raises(GeocodingError, match="Please provide a location"):
        resolve_location("   ")


def test_resolve_location_no_matches_found():
    """Nominatim returning empty list raises GeocodingError with suggestion."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = []
    mock_session.get.return_value = mock_response

    with pytest.raises(GeocodingError, match="Could not find coordinates"):
        resolve_location("NonExistentPlaceXYZ999", session=mock_session)


def test_resolve_location_rate_limit_429():
    """HTTP 429 raises informative rate limit GeocodingError."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 429
    mock_session.get.return_value = mock_response

    with pytest.raises(GeocodingError, match="rate limit reached"):
        resolve_location("Chandigarh", session=mock_session)
