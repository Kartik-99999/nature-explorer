"""Unit tests for Overpass HTTP 429 rate-limiting and Retry-After handling."""

from unittest.mock import MagicMock, patch
import pytest

from services.overpass_client import (
    OverpassClient,
    OverpassRateLimitError,
)


@patch("time.sleep", return_value=None)
def test_execute_query_429_respects_retry_after_header(mock_sleep):
    """Verify OverpassClient honors the Retry-After response header."""
    mock_session = MagicMock()

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.headers = {"Retry-After": "4"}

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.json.return_value = {
        "elements": [
            {
                "type": "node",
                "id": 1,
                "lat": 30.73,
                "lon": 76.77,
                "tags": {"natural": "peak", "name": "Recovered Peak"},
            }
        ]
    }

    mock_session.post.side_effect = [resp_429, resp_200]

    client = OverpassClient(session=mock_session, max_retries=2)
    data = client.execute_query("query")

    assert len(data["elements"]) == 1
    assert mock_session.post.call_count == 2
    # Verify sleep was called with 4.0 seconds as declared in Retry-After
    mock_sleep.assert_called_with(4.0)


@patch("time.sleep", return_value=None)
def test_execute_query_429_bounds_excessive_retry_after(mock_sleep):
    """Verify unreasonable Retry-After (e.g. 120s) is bounded to 30s max."""
    mock_session = MagicMock()

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.headers = {"Retry-After": "120"}

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.json.return_value = {"elements": []}

    mock_session.post.side_effect = [resp_429, resp_200]

    client = OverpassClient(session=mock_session, max_retries=1)
    client.execute_query("query")

    # Clamped to maximum 30.0s
    mock_sleep.assert_called_with(30.0)


@patch("time.sleep", return_value=None)
def test_execute_query_429_malformed_retry_after_fallback(mock_sleep):
    """Verify non-numeric Retry-After falls back to standard exponential backoff."""
    mock_session = MagicMock()

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.headers = {"Retry-After": "invalid_date_or_string"}

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.json.return_value = {"elements": []}

    mock_session.post.side_effect = [resp_429, resp_200]

    client = OverpassClient(session=mock_session, max_retries=1)
    client.execute_query("query")

    # Falls back to backoff_seconds (1.0)
    mock_sleep.assert_called_with(1.0)
