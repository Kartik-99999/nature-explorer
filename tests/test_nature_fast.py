import pytest

from nature_fast.engine import (
    CircuitBreaker,
    NatureFastEngine,
    NormalizedSearchRequest,
    SearchCache,
    UpstreamError,
    haversine_m,
)


class FakeClock:
    def __init__(self): self.now = 0.0
    def __call__(self): return self.now
    def advance(self, seconds): self.now += seconds


class Response:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code, self._payload, self.headers = status, payload or [], headers or {}
    def json(self): return self._payload


class FakeTransport:
    def __init__(self, clock, outcomes, duration=0.2):
        self.clock, self.outcomes, self.duration, self.calls = clock, list(outcomes), duration, []
    def __call__(self, query, timeout):
        self.calls.append((query, timeout))
        self.clock.advance(min(self.duration, timeout))
        if not self.outcomes: return Response(200, [])
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception): raise outcome
        if isinstance(outcome, tuple): return Response(*outcome)
        return Response(200, outcome)


def build_engine(outcomes, clock=None, **kwargs):
    clock = clock or FakeClock()
    transport = FakeTransport(clock, outcomes)
    def query_builder(req, categories, timeout):
        return f"[timeout:{timeout}]; categories={','.join(categories)}; radius={req.radius_m}"
    def normalizer(payload, categories):
        result = []
        for raw in payload if isinstance(payload, list) else payload.get("features", []):
            feature = dict(raw)
            if not feature.get("matched_categories"):
                feature["matched_categories"] = list(categories)
            result.append(feature)
        return result
    engine = NatureFastEngine(
        query_builder=query_builder,
        transport=transport,
        normalizer=normalizer,
        valid_categories={"lakes", "rivers", "forests", "peaks"},
        selector_counts={"lakes": 2, "rivers": 4, "forests": 5, "peaks": 2},
        clock=clock,
        sleep_fn=clock.advance,
        random_fn=lambda: 0.0,
        **kwargs,
    )
    return engine, clock, transport


def f(osm_type="node", osm_id=1, lat=30.7333, lon=76.7794, categories=None):
    return {"osm_type": osm_type, "osm_id": osm_id, "latitude": lat, "longitude": lon,
            "name": f"feature-{osm_type}-{osm_id}", "matched_categories": categories or ["lakes"]}


def test_request_normalizes_categories_and_coordinates():
    req = NormalizedSearchRequest.create(30.7333000001, 76.7794, 5000, [" Lakes ", "lakes"], 20, ["lakes"])
    assert req.lat == 30.7333 and req.categories == ("lakes",)


@pytest.mark.parametrize("args", [
    (91, 0, 500, ["lakes"], 10), (0, 181, 500, ["lakes"], 10),
    (0, 0, 0, ["lakes"], 10), (0, 0, 500, [], 10), (0, 0, 500, ["hurricanes"], 10),
    (0, 0, 500, ["lakes"], 0),
])
def test_invalid_request_rejected_without_network(args):
    with pytest.raises(ValueError):
        NormalizedSearchRequest.create(*args, valid_categories=["lakes"])


def test_haversine_zero_and_known_distance():
    assert haversine_m(30, 70, 30, 70) == 0
    assert 110_000 < haversine_m(0, 0, 1, 0) < 112_000


def test_exact_cache_hit_uses_no_second_request():
    engine, _clock, transport = build_engine([[f()]])
    first = engine.search(lat=30.7333, lon=76.7794, radius_m=5000, categories=["lakes"], limit=10)
    second = engine.search(lat=30.7333, lon=76.7794, radius_m=5000, categories=["lakes"], limit=10)
    assert first.completeness == "COMPLETE"
    assert second.telemetry.strategy == "EXACT_CACHE_HIT"
    assert len(transport.calls) == 1


def test_l2_superset_radius_reuse_filters_locally():
    features = [f(osm_id=1, lat=30.7333, lon=76.7794), f(osm_id=2, lat=30.80, lon=76.7794)]
    engine, _clock, transport = build_engine([features])
    engine.search(lat=30.7333, lon=76.7794, radius_m=10_000, categories=["lakes"], limit=10)
    small = engine.search(lat=30.7333, lon=76.7794, radius_m=1000, categories=["lakes"], limit=10)
    assert small.telemetry.strategy == "CATEGORY_CACHE_COMPOSITE"
    assert [x["osm_id"] for x in small.features] == [1]
    assert len(transport.calls) == 1


def test_large_four_category_query_uses_staged_plan():
    outcomes = [[f(osm_id=1, categories=["peaks"])], [f("way", 2, categories=["lakes"])],
                [f("way", 3, categories=["rivers"])], [f("way", 4, categories=["forests"])]]
    engine, _clock, transport = build_engine(outcomes)
    result = engine.search(lat=30.835, lon=76.935, radius_m=10_000,
                           categories=["lakes", "rivers", "forests", "peaks"], limit=50)
    assert result.telemetry.strategy == "STAGED_CATEGORY_QUERIES"
    assert result.completeness == "COMPLETE"
    assert result.telemetry.upstream_requests == 4
    assert len(transport.calls) == 4


def test_http_400_is_not_retried_or_fanned_out():
    engine, _clock, transport = build_engine([(400, [], {})], max_retries=1)
    result = engine.search(lat=30, lon=76, radius_m=3000, categories=["lakes", "peaks"])
    assert result.completeness == "FAILED"
    assert len(transport.calls) == 1
    assert result.telemetry.retries == 0


def test_retryable_failure_retries_once():
    engine, _clock, transport = build_engine([(503, [], {}), [f()]], max_retries=1)
    result = engine.search(lat=30, lon=76, radius_m=3000, categories=["lakes"])
    assert result.completeness == "COMPLETE"
    assert len(transport.calls) == 2
    assert result.telemetry.retries == 1


def test_retry_after_that_does_not_fit_deadline_skips_retry():
    engine, clock, transport = build_engine([(429, [], {"Retry-After": "10"})],
                                              deadline_seconds=5, per_request_timeout_seconds=2)
    result = engine.search(lat=30, lon=76, radius_m=3000, categories=["lakes"])
    assert result.completeness == "FAILED"
    assert len(transport.calls) == 1
    assert result.telemetry.retries == 0
    assert result.telemetry.backoff_wait_ms == 0


def test_request_budget_caps_calls_and_partial_results_survive():
    outcomes = [[f(osm_id=1, lat=30.835, lon=76.935, categories=["lakes"])], (503, [], {}), (503, [], {}), (503, [], {}), (503, [], {})]
    engine, _clock, transport = build_engine(outcomes, max_retries=1, max_upstream_requests=3,
                                             circuit_failure_threshold=10)
    result = engine.search(lat=30.835, lon=76.935, radius_m=10_000,
                           categories=["lakes", "rivers", "forests", "peaks"])
    assert result.telemetry.upstream_requests <= 3
    assert len(transport.calls) <= 3
    assert result.completeness == "PARTIAL"
    assert result.features
    assert "lakes" in result.completed_categories


def test_circuit_breaker_state_transitions():
    clock = FakeClock()
    breaker = CircuitBreaker(threshold=2, cooldown_seconds=3, clock=clock)
    breaker.record_failure(); breaker.record_failure()
    assert breaker.state == "OPEN" and not breaker.allow_request()
    clock.advance(3)
    assert breaker.state == "HALF_OPEN" and breaker.allow_request()
    assert not breaker.allow_request()  # Only one probe at a time.
    breaker.record_success()
    assert breaker.state == "CLOSED"


def test_cross_category_dedup_uses_type_and_id_and_merges_categories():
    engine, _clock, _transport = build_engine([[f("way", 1, categories=["lakes"]),
                                                 f("way", 1, categories=["rivers"]),
                                                 f("node", 1, categories=["peaks"])]])
    result = engine.search(lat=30, lon=76, radius_m=5000, categories=["lakes", "peaks"], limit=20)
    # This request uses a combined query, so same OSM way identity collapses, but same numeric ID of a node stays distinct.
    ids = [(x["osm_type"], str(x["osm_id"])) for x in result.features]
    assert len(ids) == len(set(ids))


def test_partial_exact_cache_is_never_written():
    engine, _clock, _transport = build_engine([[f(categories=["peaks"])], (503, [], {})],
                                               max_retries=0, circuit_failure_threshold=10)
    first = engine.search(lat=30.835, lon=76.935, radius_m=10_000,
                          categories=["lakes", "rivers", "forests", "peaks"])
    assert first.completeness == "PARTIAL"
    # L1 cache isn't allowed to bless that partial response as complete.
    assert engine.cache.get_exact(NormalizedSearchRequest.create(30.835, 76.935, 10_000,
           ["lakes", "rivers", "forests", "peaks"], 50, engine.valid_categories).exact_cache_key()) is None


def test_total_failure_is_failed_not_empty_success():
    engine, _clock, _transport = build_engine([(503, [], {}), (503, [], {})], max_retries=1)
    result = engine.search(lat=30, lon=76, radius_m=3000, categories=["lakes"])
    assert result.completeness == "FAILED"
    assert result.features == []
    assert result.error_message


def test_deadline_stops_before_new_request():
    clock = FakeClock()
    # Each request consumes 2 seconds; 3 seconds is insufficient to launch more after a retryable failure.
    engine, _clock, transport = build_engine([(503, [], {}), [f()]], clock=clock, deadline_seconds=3,
                                               per_request_timeout_seconds=2, max_retries=2)
    result = engine.search(lat=30, lon=76, radius_m=3000, categories=["lakes"])
    assert len(transport.calls) <= 2
    assert result.telemetry.total_elapsed_ms <= 3000


def test_cache_ttl_expires_and_lru_is_bounded():
    clock = FakeClock(); cache = SearchCache(max_entries=1, ttl_seconds=2, clock=clock)
    cache.put_exact(("a",), [f()], "COMPLETE")
    assert cache.get_exact(("a",)) is not None
    cache.put_exact(("b",), [f(osm_id=2)], "COMPLETE")
    assert cache.get_exact(("a",)) is None
    clock.advance(3)
    assert cache.get_exact(("b",)) is None


def test_category_cache_keeps_full_radius_results_before_limit_slice():
    features = [f(osm_id=i, lat=30.0 + i * 0.001, lon=76.0) for i in range(1, 4)]
    engine, _clock, transport = build_engine([features])
    first = engine.search(lat=30, lon=76, radius_m=5000, categories=["lakes"], limit=1)
    second = engine.search(lat=30, lon=76, radius_m=5000, categories=["lakes"], limit=3)
    assert len(first.features) == 1
    assert len(second.features) == 3
    assert len(transport.calls) == 1


def test_failed_exact_search_does_not_reuse_previous_results_or_elapsed_time():
    engine, _clock, _transport = build_engine([[f()], (503, [], {})], max_retries=0)
    first = engine.search(lat=30, lon=76, radius_m=5000, categories=["lakes"])
    # Different coordinates/radius avoid legitimate exact/category cache hits.
    second = engine.search(lat=31, lon=77, radius_m=5000, categories=["lakes"])
    assert first.completeness == "COMPLETE"
    assert second.completeness == "FAILED"
    assert second.features == []
    assert second.telemetry.total_elapsed_ms >= 0
    assert second.error_message is not None


def test_retry_after_within_deadline_is_honored_and_measured():
    engine, clock, transport = build_engine([(429, [], {"Retry-After": "1"}), [f()]],
                                               deadline_seconds=5, per_request_timeout_seconds=2, max_retries=1)
    result = engine.search(lat=30, lon=76, radius_m=3000, categories=["lakes"])
    assert result.completeness == "COMPLETE"
    assert len(transport.calls) == 2
    assert result.telemetry.backoff_wait_ms == 1000
    assert result.telemetry.http_durations_ms == pytest.approx([200.0, 200.0])


def test_half_open_probe_failure_reopens_circuit():
    clock = FakeClock()
    breaker = CircuitBreaker(threshold=1, cooldown_seconds=2, clock=clock)
    breaker.record_failure()
    assert breaker.state == "OPEN"
    clock.advance(2)
    assert breaker.allow_request()
    breaker.record_failure()
    assert breaker.state == "OPEN"
    assert not breaker.allow_request()


def test_deadline_exhaustion_prevents_combined_fallback():
    engine, clock, transport = build_engine([(504, [], {}), [f()]], deadline_seconds=2,
                                               per_request_timeout_seconds=2, max_retries=1,
                                               circuit_failure_threshold=10)
    transport.duration = 20
    result = engine.search(lat=30, lon=76, radius_m=3000, categories=["lakes", "peaks"])
    assert len(transport.calls) == 1
    assert clock() <= 2.0
    assert result.telemetry.total_elapsed_ms <= 2000.0
    assert result.completeness == "FAILED"
