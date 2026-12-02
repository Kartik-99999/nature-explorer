"""Unit tests for Overpass API client and query construction."""

from unittest.mock import MagicMock, patch
import pytest
import requests

from services.overpass_client import (
    DEFAULT_OVERPASS_ENDPOINT,
    MAX_SEARCH_RADIUS_KM,
    OverpassClient,
    OverpassConnectionError,
    OverpassError,
    OverpassPayloadError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from tests.fixtures.mock_overpass_responses import (
    load_sample_overpass_fixture,
    make_overpass_remark_error,
)


def test_build_query_single_terrain():
    """Verify Overpass QL query construction for a single terrain category."""
    client = OverpassClient()
    query = client.build_query(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=5.0,
        terrain_types=["rivers"],
    )

    assert "[out:json]" in query
    assert "[timeout:25]" in query
    # Radius 5.0 km -> 5000 meters
    assert "(around:5000,30.7333,76.7794)" in query
    assert 'way["waterway"="river"]' in query
    assert "out tags center;" in query


def test_build_query_multiple_terrains_and_predicates():
    """Verify Overpass QL construction handles multiple terrain categories and alternatives."""
    client = OverpassClient()
    query = client.build_query(
        latitude=30.7333,
        longitude=76.7794,
        radius_km=10.0,
        terrain_types=["lakes", "forests"],
    )

    # Lakes predicates
    assert '["natural"="water"]["water"="lake"]' in query
    assert '["landuse"="reservoir"]' in query

    # Forests predicates
    assert '["natural"="wood"]' in query
    assert '["landuse"="forest"]' in query


def test_build_query_validation_errors():
    """Verify query builder rejects invalid coordinates, radii, and empty terrain lists."""
    client = OverpassClient()

    # Invalid latitude
    with pytest.raises(ValueError, match="Latitude 100.0 is outside valid range"):
        client.build_query(100.0, 76.0, 5.0, ["rivers"])

    # Zero or negative radius
    with pytest.raises(ValueError, match="Radius must be strictly positive"):
        client.build_query(30.0, 76.0, 0.0, ["rivers"])

    with pytest.raises(ValueError, match="Radius must be strictly positive"):
        client.build_query(30.0, 76.0, -2.0, ["rivers"])

    # Excessively large radius
    with pytest.raises(ValueError, match="exceeds maximum permitted radius"):
        client.build_query(30.0, 76.0, MAX_SEARCH_RADIUS_KM + 10.0, ["rivers"])

    # Empty terrains
    with pytest.raises(ValueError, match="At least one terrain type must be selected"):
        client.build_query(30.0, 76.0, 5.0, [])

    # Unknown terrain
    with pytest.raises(ValueError, match="Unknown terrain type"):
        client.build_query(30.0, 76.0, 5.0, ["unknown_biome"])


def test_execute_query_success():
    """Verify successful query execution returns parsed JSON data."""
    mock_session = MagicMock()
    fixture = load_sample_overpass_fixture()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = fixture
    mock_session.post.return_value = mock_response

    client = OverpassClient(session=mock_session)
    result = client.execute_query("[out:json]; node(1); out;")

    assert result == fixture
    mock_session.post.assert_called_once()


def test_execute_query_400_bad_request_fails_immediately():
    """HTTP 400 Bad Request indicates invalid syntax; must not retry."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 400
    mock_response.text = "Error: line 1: parse error: unexpected token"
    mock_session.post.return_value = mock_response

    client = OverpassClient(session=mock_session, max_retries=3)

    with pytest.raises(OverpassQueryError, match="rejected query as invalid"):
        client.execute_query("bad query syntax")

    # Ensure no retries were attempted for 400 Bad Request
    assert mock_session.post.call_count == 1


@patch("time.sleep", return_value=None)
def test_execute_query_429_rate_limiting_retries_and_raises(mock_sleep):
    """HTTP 429 Too Many Requests retries with backoff and raises OverpassRateLimitError if exhausted."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 429
    mock_session.post.return_value = mock_response

    client = OverpassClient(session=mock_session, max_retries=2)

    with pytest.raises(OverpassRateLimitError, match="rate limit exceeded"):
        client.execute_query("query")

    # Initial attempt + 2 retries = 3 total calls
    assert mock_session.post.call_count == 3
    assert mock_sleep.call_count == 2


@patch("time.sleep", return_value=None)
def test_execute_query_transient_503_recovers(mock_sleep):
    """Verify transient 503 error recovers if a subsequent attempt succeeds."""
    mock_session = MagicMock()

    resp_fail = MagicMock()
    resp_fail.status_code = 503
    resp_fail.text = "Service Unavailable"

    resp_ok = MagicMock()
    resp_ok.status_code = 200
    resp_ok.json.return_value = {"elements": [{"id": 1, "type": "node"}]}

    mock_session.post.side_effect = [resp_fail, resp_ok]

    client = OverpassClient(session=mock_session, max_retries=2)
    data = client.execute_query("query")

    assert len(data["elements"]) == 1
    assert mock_session.post.call_count == 2
    assert mock_sleep.call_count == 1


def test_execute_query_malformed_non_json_payload():
    """Verify HTML or invalid payload raises OverpassPayloadError."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.side_effect = ValueError("No JSON object could be decoded")
    mock_response.text = "<html><body>504 Gateway Timeout HTML</body></html>"
    mock_session.post.return_value = mock_response

    client = OverpassClient(session=mock_session)

    with pytest.raises(OverpassPayloadError, match="Failed to parse Overpass response as JSON"):
        client.execute_query("query")


def test_execute_query_runtime_error_remark_in_json():
    """Overpass sometimes returns HTTP 200 with runtime error remark in JSON."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = make_overpass_remark_error("runtime error: Query timed out")
    mock_session.post.return_value = mock_response

    client = OverpassClient(session=mock_session)

    with pytest.raises(OverpassTimeoutError, match="Query timed out"):
        client.execute_query("query")


@patch("time.sleep", return_value=None)
def test_execute_query_rate_limit_remark_in_json(mock_sleep):
    """Overpass HTTP 200 with rate limit remark raises OverpassRateLimitError."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = make_overpass_remark_error("runtime error: open query slot limit reached")
    mock_session.post.return_value = mock_response

    client = OverpassClient(session=mock_session, max_retries=1)

    with pytest.raises(OverpassRateLimitError, match="slot limit reached"):
        client.execute_query("query")


@patch("time.sleep", return_value=None)
def test_execute_query_network_timeout(mock_sleep):
    """Network socket timeout raises OverpassTimeoutError after retries."""
    mock_session = MagicMock()
    mock_session.post.side_effect = requests.exceptions.Timeout("Read timed out")

    client = OverpassClient(session=mock_session, max_retries=1)

    with pytest.raises(OverpassTimeoutError, match="request timed out"):
        client.execute_query("query")

    assert mock_session.post.call_count == 2


@patch("time.sleep", return_value=None)
def test_execute_query_connection_error(mock_sleep):
    """Network connection failure raises OverpassConnectionError after retries."""
    mock_session = MagicMock()
    mock_session.post.side_effect = requests.exceptions.ConnectionError("Name or service not known")

    client = OverpassClient(session=mock_session, max_retries=1)

    with pytest.raises(OverpassConnectionError, match="Failed to connect"):
        client.execute_query("query")

    assert mock_session.post.call_count == 2
