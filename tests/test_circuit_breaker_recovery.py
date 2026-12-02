"""Deterministic offline tests for NATURE-FAST circuit breaker recovery behavior.

Verifies:
1. Cooldown transition from OPEN to HALF_OPEN using a fake monotonic clock.
2. Single controlled probe in HALF_OPEN (rejecting concurrent probes).
3. Probe failure reopens circuit to OPEN, restarts cooldown, and skips remaining categories cleanly.
4. Probe success closes circuit to CLOSED, completes remaining categories in the search.
5. Unsent categories are marked 'Circuit breaker OPEN; upstream request skipped' without confusing abort phrasing.
6. search_places raises OverpassCircuitBreakerError when circuit is open or probe fails.
"""

from __future__ import annotations

from unittest.mock import MagicMock
import pytest

from nature_fast.engine import (
    CircuitBreaker,
    NatureFastEngine,
    NormalizedSearchRequest,
    UpstreamError,
)
from services.nature_fast_adapter import build_nature_fast_engine
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassClient,
    OverpassTimeoutError,
)
from services.search import search_places


class FakeClock:
    """Deterministic monotonic clock for offline testing."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


class DummyResponse:
    def __init__(self, status_code: int = 200, payload: dict | list | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {"elements": []}
        self.headers = {}

    def json(self) -> dict | list:
        return self._payload


def test_cooldown_transition_to_half_open_with_fake_clock():
    """Circuit transitions from OPEN to HALF_OPEN only after cooldown expires."""
    clock = FakeClock(100.0)
    breaker = CircuitBreaker(threshold=3, cooldown_seconds=45.0, clock=clock)

    assert breaker.state == "CLOSED"

    # Trip breaker
    breaker.record_failure(retryable=True)
    breaker.record_failure(retryable=True)
    breaker.record_failure(retryable=True)
    assert breaker.state == "OPEN"
    assert breaker.allow_request() is False

    # 44 seconds elapsed: still OPEN
    clock.advance(44.0)
    assert breaker.state == "OPEN"
    assert breaker.allow_request() is False

    # 45 seconds elapsed: transitions to HALF_OPEN
    clock.advance(1.0)
    assert breaker.state == "HALF_OPEN"
    assert breaker.allow_request() is True


def test_half_open_allows_single_in_flight_probe_rejects_concurrent():
    """In HALF_OPEN state, exactly one probe request is permitted in-flight."""
    clock = FakeClock(100.0)
    breaker = CircuitBreaker(threshold=1, cooldown_seconds=45.0, clock=clock)

    breaker.record_failure()
    assert breaker.state == "OPEN"

    clock.advance(45.0)
    assert breaker.state == "HALF_OPEN"

    # First request becomes the in-flight probe
    assert breaker.allow_request() is True

    # Concurrent second request while probe is in flight is rejected
    assert breaker.allow_request() is False
    assert breaker.state == "HALF_OPEN"


def test_probe_failure_reopens_circuit_and_restarts_cooldown():
    """Probe failure in HALF_OPEN immediately reopens circuit and restarts cooldown."""
    clock = FakeClock(100.0)
    breaker = CircuitBreaker(threshold=2, cooldown_seconds=45.0, clock=clock)

    # Trip to OPEN
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == "OPEN"

    # Cooldown expires -> HALF_OPEN
    clock.advance(45.0)
    assert breaker.state == "HALF_OPEN"

    # Launch probe and fail it
    assert breaker.allow_request() is True
    breaker.record_failure(retryable=True)

    # Must immediately be OPEN again
    assert breaker.state == "OPEN"
    assert breaker.allow_request() is False

    # Cooldown must be measured from the new failure time
    clock.advance(44.0)
    assert breaker.state == "OPEN"
    assert breaker.allow_request() is False

    clock.advance(1.0)
    assert breaker.state == "HALF_OPEN"
    assert breaker.allow_request() is True


def test_probe_failure_non_retryable_also_reopens_circuit():
    """Non-retryable probe failure in HALF_OPEN must also reopen circuit without dangling probe."""
    clock = FakeClock(100.0)
    breaker = CircuitBreaker(threshold=1, cooldown_seconds=45.0, clock=clock)

    breaker.record_failure()
    assert breaker.state == "OPEN"

    clock.advance(45.0)
    assert breaker.state == "HALF_OPEN"

    assert breaker.allow_request() is True
    # Non-retryable error (e.g. 400 or query building error)
    breaker.record_failure(retryable=False)

    assert breaker.state == "OPEN"
    assert breaker.allow_request() is False


def test_probe_success_closes_circuit_and_resets_failures():
    """Probe success in HALF_OPEN transitions state to CLOSED and resets failure counter."""
    clock = FakeClock(100.0)
    breaker = CircuitBreaker(threshold=3, cooldown_seconds=45.0, clock=clock)

    breaker.record_failure()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == "OPEN"

    clock.advance(45.0)
    assert breaker.state == "HALF_OPEN"

    assert breaker.allow_request() is True
    breaker.record_success()

    assert breaker.state == "CLOSED"
    assert breaker.allow_request() is True
    # Verify consecutive failures reset: a single failure does not trip threshold=3
    breaker.record_failure()
    assert breaker.state == "CLOSED"


def test_engine_search_circuit_open_skips_uncached_without_network():
    """When circuit is OPEN, search skips all uncached categories without network calls."""
    clock = FakeClock(100.0)
    calls = []

    def mock_transport(query, timeout):
        calls.append((query, timeout))
        return DummyResponse()

    engine = NatureFastEngine(
        query_builder=lambda req, cats, to: f"query for {','.join(cats)}",
        transport=mock_transport,
        normalizer=lambda p, cats: [],
        valid_categories=["rivers", "forests", "lakes", "hills_peaks"],
        selector_counts={"rivers": 2, "forests": 2, "lakes": 2, "hills_peaks": 2},
        clock=clock,
        sleep_fn=clock.advance,
        circuit_failure_threshold=1,
        circuit_cooldown_seconds=45.0,
    )

    # Trip breaker
    engine.breaker.record_failure()
    assert engine.breaker.state == "OPEN"

    outcome = engine.search(
        lat=30.7333,
        lon=76.7794,
        radius_m=5000,
        categories=["rivers", "forests", "lakes", "hills_peaks"],
    )

    assert len(calls) == 0  # Zero network requests!
    assert outcome.completeness == "FAILED"
    for cat in ["rivers", "forests", "lakes", "hills_peaks"]:
        assert outcome.failed_categories[cat] == "Circuit breaker OPEN; upstream request skipped"
        assert "Aborted after upstream stop condition" not in outcome.failed_categories[cat]


def test_engine_search_half_open_probe_failure_labels_categories_cleanly():
    """In HALF_OPEN, exactly one probe is sent. On failure, remaining categories are skipped cleanly."""
    clock = FakeClock(100.0)
    calls = []

    def failing_transport(query, timeout):
        calls.append((query, timeout))
        raise UpstreamError("Overpass HTTP 504 Gateway Timeout", status_code=504, retryable=True)

    engine = NatureFastEngine(
        query_builder=lambda req, cats, to: f"query for {','.join(cats)}",
        transport=failing_transport,
        normalizer=lambda p, cats: [],
        valid_categories=["rivers", "forests", "lakes", "hills_peaks"],
        selector_counts={"rivers": 4, "forests": 3, "lakes": 1, "hills_peaks": 2},
        clock=clock,
        sleep_fn=clock.advance,
        circuit_failure_threshold=1,
        circuit_cooldown_seconds=45.0,
    )

    # Trip breaker
    engine.breaker.record_failure()
    assert engine.breaker.state == "OPEN"

    # Cooldown expires -> HALF_OPEN
    clock.advance(45.0)
    assert engine.breaker.state == "HALF_OPEN"

    outcome = engine.search(
        lat=30.7333,
        lon=76.7794,
        radius_m=5000,
        categories=["rivers", "forests", "lakes", "hills_peaks"],
    )

    # Exactly 1 probe request was sent upstream (cheapest category: lakes with selector count 1)
    assert len(calls) == 1
    assert "lakes" in calls[0][0]

    # Breaker re-opened
    assert engine.breaker.state == "OPEN"
    assert outcome.completeness == "FAILED"

    # Check category labeling:
    # 1. The probe category shows recovery probe failed
    assert "Recovery probe failed" in outcome.failed_categories["lakes"]
    # 2. Other categories show circuit breaker OPEN skipped, NOT 'Aborted after upstream stop condition'
    for unsent in ["rivers", "forests", "hills_peaks"]:
        assert outcome.failed_categories[unsent] == "Circuit breaker OPEN; upstream request skipped"
        assert "Aborted after upstream stop condition" not in outcome.failed_categories[unsent]


def test_engine_search_half_open_probe_success_recovers_and_queries_remaining():
    """In HALF_OPEN, probe success closes circuit and subsequent categories are queried normally."""
    clock = FakeClock(100.0)
    calls = []

    def successful_transport(query, timeout):
        calls.append((query, timeout))
        return DummyResponse(200, {
            "elements": [
                {
                    "type": "node",
                    "id": len(calls),
                    "lat": 30.7333,
                    "lon": 76.7794,
                    "tags": {"natural": "water"},
                }
            ]
        })

    def mock_normalizer(payload, categories):
        return [
            {
                "osm_type": "node",
                "osm_id": el["id"],
                "latitude": el["lat"],
                "longitude": el["lon"],
                "matched_categories": list(categories),
            }
            for el in payload.get("elements", [])
        ]

    engine = NatureFastEngine(
        query_builder=lambda req, cats, to: f"query for {','.join(cats)}",
        transport=successful_transport,
        normalizer=mock_normalizer,
        valid_categories=["rivers", "forests", "lakes", "hills_peaks"],
        selector_counts={"rivers": 4, "forests": 3, "lakes": 1, "hills_peaks": 2},
        clock=clock,
        sleep_fn=clock.advance,
        circuit_failure_threshold=1,
        circuit_cooldown_seconds=45.0,
    )

    # Trip breaker
    engine.breaker.record_failure()
    assert engine.breaker.state == "OPEN"

    # Cooldown expires -> HALF_OPEN
    clock.advance(45.0)
    assert engine.breaker.state == "HALF_OPEN"

    outcome = engine.search(
        lat=30.7333,
        lon=76.7794,
        radius_m=5000,
        categories=["rivers", "forests", "lakes", "hills_peaks"],
    )

    # All 4 categories were queried (lakes probe succeeded -> circuit closed -> remaining 3 executed)
    assert len(calls) == 4
    assert engine.breaker.state == "CLOSED"
    assert outcome.completeness == "COMPLETE"
    assert len(outcome.features) == 4
    assert len(outcome.failed_categories) == 0


def test_search_places_raises_overpass_circuit_breaker_error():
    """search_places raises typed OverpassCircuitBreakerError when circuit is open."""
    mock_client = MagicMock(spec=OverpassClient)
    mock_client.build_query.return_value = "query"
    mock_client.execute_query.side_effect = OverpassTimeoutError("Gateway timeout")

    engine = build_nature_fast_engine(client=mock_client, circuit_failure_threshold=1)

    # First search trips breaker
    with pytest.raises(OverpassTimeoutError):
        search_places(30.7333, 76.7794, 5.0, ["lakes"], engine=engine, use_cache=False)

    assert engine.breaker.state == "OPEN"

    # Second search raises typed OverpassCircuitBreakerError
    with pytest.raises(OverpassCircuitBreakerError) as exc_info:
        search_places(30.7333, 76.7794, 5.0, ["rivers", "forests"], engine=engine, use_cache=False)

    assert "circuit breaker" in str(exc_info.value).lower()
    assert isinstance(exc_info.value, OverpassCircuitBreakerError)
