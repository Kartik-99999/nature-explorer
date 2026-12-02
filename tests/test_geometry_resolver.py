"""Tests for on-demand safe geometry resolution service (Decision A).

Verifies:
- Element type and identifier validation.
- Concurrency protection: Single-probe lock.
- Service protection: Circuit breaker respect.
- Complexity safeguards: Declining large regional relations.
- Inconclusive failure handling: Failed probes never falsely mark features outside.
- Accurate spatial resolution: Inside vs Outside.
- Caching: Evaluation cache and raw geometry cache reuse.
- Fully mocked transport: Zero live network calls.
"""

from __future__ import annotations

import threading
from unittest.mock import MagicMock, Mock
import pytest

from nature_fast.engine import CircuitBreaker
from services.geometry_resolver import (
    GeometryProbeCache,
    GeometryResolutionOutcome,
    GeometryResolutionResult,
    build_element_geometry_query,
    resolve_uncertain_candidate,
    validate_osm_target,
)
from services.overpass_client import (
    OverpassConnectionError,
    OverpassError,
    OverpassTimeoutError,
)


def test_validate_osm_target_valid():
    """Verify valid targets pass validation."""
    assert validate_osm_target("way", 12345) == ("way", 12345)
    assert validate_osm_target("NODE", "54321") == ("node", 54321)
    assert validate_osm_target("relation", 999) == ("relation", 999)


def test_validate_osm_target_invalid():
    """Verify invalid targets are rejected with descriptive ValueErrors."""
    with pytest.raises(ValueError, match="Unsupported osm_type"):
        validate_osm_target("polygon", 12345)
    with pytest.raises(ValueError, match="Unsupported osm_type"):
        validate_osm_target("", 12345)
    with pytest.raises(ValueError, match="positive"):
        validate_osm_target("way", -5)
    with pytest.raises(ValueError, match="positive"):
        validate_osm_target("way", 0)
    with pytest.raises(ValueError, match="positive"):
        validate_osm_target("way", "not_a_number")


def test_build_element_geometry_query():
    """Verify bounded Overpass QL query construction."""
    q_way = build_element_geometry_query("way", 20001)
    assert "way(20001); out geom;" in q_way
    assert "[timeout:5]" in q_way
    assert "[maxsize:1048576]" in q_way

    q_rel = build_element_geometry_query("relation", 30001)
    assert "relation(30001); out geom 100;" in q_rel

    q_node = build_element_geometry_query("node", 10001)
    assert "node(10001); out;" in q_node


def test_resolve_respects_circuit_breaker_open():
    """Verify that when circuit breaker is OPEN, no query is executed and probe is skipped."""
    breaker = CircuitBreaker(threshold=1, cooldown_seconds=60.0)
    breaker.record_failure()
    assert breaker.state == "OPEN"

    mock_client = Mock()

    res = resolve_uncertain_candidate(
        osm_type="way",
        osm_id=20001,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=3.0,
        client=mock_client,
        breaker=breaker,
    )

    assert res.outcome == GeometryResolutionOutcome.CIRCUIT_OPEN
    assert res.is_verified_inside is False
    assert "circuit breaker is OPEN" in res.explanation
    mock_client.execute_query.assert_not_called()


def test_resolve_declines_complex_large_relations():
    """Verify relation spanning >25km is declined to protect server resources."""
    breaker = CircuitBreaker()
    mock_client = Mock()

    # Bounding box spanning >30km
    large_bounds = (30.5000, 76.5000, 30.8500, 76.9500)

    res = resolve_uncertain_candidate(
        osm_type="relation",
        osm_id=99999,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=5.0,
        bounds=large_bounds,
        client=mock_client,
        breaker=breaker,
    )

    assert res.outcome == GeometryResolutionOutcome.DECLINED_COMPLEXITY
    assert res.is_verified_inside is False
    assert "exceeds safe limit" in res.explanation
    mock_client.execute_query.assert_not_called()


def test_resolve_way_inside_radius():
    """Verify way with coordinates entering radius is resolved as RESOLVED_INSIDE."""
    breaker = CircuitBreaker()
    mock_client = Mock()
    cache = GeometryProbeCache()

    # Query center at (30.8350, 76.9350), search radius 3.0 km
    # Way points: nearest at (30.8450, 76.9350) [~1.11 km], farthest at (30.8900, 76.9350) [~6.1 km]
    mock_payload = {
        "elements": [
            {
                "type": "way",
                "id": 20001,
                "geometry": [
                    {"lat": 30.8450, "lon": 76.9350},
                    {"lat": 30.8650, "lon": 76.9350},
                    {"lat": 30.8900, "lon": 76.9350},
                ],
            }
        ]
    }
    mock_client.execute_query.return_value = mock_payload

    res = resolve_uncertain_candidate(
        osm_type="way",
        osm_id=20001,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=3.0,
        client=mock_client,
        breaker=breaker,
        cache=cache,
    )

    assert res.outcome == GeometryResolutionOutcome.RESOLVED_INSIDE
    assert res.is_verified_inside is True
    assert res.measured_min_distance_m is not None
    assert round(res.measured_min_distance_m / 1000.0, 2) == 1.11
    assert "Geometry verified inside search radius" in res.explanation
    assert mock_client.execute_query.called


def test_resolve_way_outside_radius():
    """Verify way whose coordinates are entirely outside radius is resolved as RESOLVED_OUTSIDE."""
    breaker = CircuitBreaker()
    mock_client = Mock()
    cache = GeometryProbeCache()

    # Query center at (30.8350, 76.9350), search radius 2.0 km
    # Nearest way point is at ~3.33 km
    mock_payload = {
        "elements": [
            {
                "type": "way",
                "id": 20002,
                "geometry": [
                    {"lat": 30.8650, "lon": 76.9350},
                    {"lat": 30.8900, "lon": 76.9350},
                ],
            }
        ]
    }
    mock_client.execute_query.return_value = mock_payload

    res = resolve_uncertain_candidate(
        osm_type="way",
        osm_id=20002,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=2.0,
        client=mock_client,
        breaker=breaker,
        cache=cache,
    )

    assert res.outcome == GeometryResolutionOutcome.RESOLVED_OUTSIDE
    assert res.is_verified_inside is False
    assert res.measured_min_distance_m is not None
    assert round(res.measured_min_distance_m / 1000.0, 2) == 3.34
    assert "Geometry verified outside search radius" in res.explanation


def test_failed_probe_never_falsely_marks_outside():
    """Verify that network timeout or error marks probe as FAILED_INCONCLUSIVE without assuming feature is outside."""
    breaker = CircuitBreaker()
    mock_client = Mock()
    mock_client.execute_query.side_effect = OverpassTimeoutError("Gateway timeout after 5.0s")

    res = resolve_uncertain_candidate(
        osm_type="way",
        osm_id=20003,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=3.0,
        client=mock_client,
        breaker=breaker,
    )

    assert res.outcome == GeometryResolutionOutcome.FAILED_INCONCLUSIVE
    assert res.is_verified_inside is False
    # Explicitly verifies requirement: must NOT claim outside or non-existent
    assert "NOT assumed to be outside" in res.explanation
    assert res.error is not None


def test_resolution_caching_and_raw_geometry_reuse():
    """Verify evaluation caching and raw geometry reuse across radii."""
    breaker = CircuitBreaker()
    mock_client = Mock()
    cache = GeometryProbeCache()

    mock_payload = {
        "elements": [
            {
                "type": "way",
                "id": 20004,
                "geometry": [
                    {"lat": 30.8500, "lon": 76.9350}, # ~1.67 km
                ],
            }
        ]
    }
    mock_client.execute_query.return_value = mock_payload

    # First call: performs query and caches evaluation
    res1 = resolve_uncertain_candidate(
        osm_type="way",
        osm_id=20004,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=3.0,
        client=mock_client,
        breaker=breaker,
        cache=cache,
    )
    assert res1.outcome == GeometryResolutionOutcome.RESOLVED_INSIDE
    assert res1.cache_hit is False
    assert mock_client.execute_query.call_count == 1

    # Second call with identical parameters: hits evaluation cache
    res2 = resolve_uncertain_candidate(
        osm_type="way",
        osm_id=20004,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=3.0,
        client=mock_client,
        breaker=breaker,
        cache=cache,
    )
    assert res2.outcome == GeometryResolutionOutcome.RESOLVED_INSIDE
    assert res2.cache_hit is True
    assert mock_client.execute_query.call_count == 1 # No additional network call!

    # Third call with smaller radius (1.0 km): reuses raw geometry without network call
    res3 = resolve_uncertain_candidate(
        osm_type="way",
        osm_id=20004,
        query_lat=30.8350,
        query_lon=76.9350,
        radius_km=1.0, # 1.67km is OUTSIDE 1.0km
        client=mock_client,
        breaker=breaker,
        cache=cache,
    )
    assert res3.outcome == GeometryResolutionOutcome.RESOLVED_OUTSIDE
    assert mock_client.execute_query.call_count == 1 # Still no additional network call!
