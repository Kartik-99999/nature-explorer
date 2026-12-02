"""Deterministic, offline NATURE-FAST scenario benchmark (all timings are simulated)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nature_fast.engine import NatureFastEngine


class FakeClock:
    def __init__(self): self.now = 0.0
    def __call__(self): return self.now
    def advance(self, amount): self.now += amount


class Response:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code, self.payload, self.headers = status, payload if payload is not None else [], headers or {}
    def json(self): return self.payload


class Transport:
    def __init__(self, clock, outcomes, duration=0.2):
        self.clock, self.outcomes, self.duration, self.calls = clock, list(outcomes), duration, 0
    def __call__(self, query, timeout):
        self.calls += 1
        self.clock.advance(min(self.duration, timeout))
        if not self.outcomes: return Response(200, [])
        out = self.outcomes.pop(0)
        if isinstance(out, BaseException): raise out
        if isinstance(out, tuple): return Response(*out)
        return Response(200, out)


def feature(osm_type="node", osm_id=1, lat=30.835, lon=76.935, categories=("lakes",)):
    return {"osm_type": osm_type, "osm_id": osm_id, "latitude": lat, "longitude": lon,
            "name": f"feature-{osm_type}-{osm_id}", "matched_categories": list(categories)}


def build(outcomes, *, clock=None, duration=0.2, **settings):
    clock = clock or FakeClock()
    transport = Transport(clock, outcomes, duration)
    def query_builder(req, cats, timeout): return f"[timeout:{timeout}]; {','.join(cats)}"
    def normalizer(payload, cats):
        rows = payload if isinstance(payload, list) else payload.get("features", [])
        normalized = []
        for row in rows:
            item = dict(row)
            if not item.get("matched_categories"):
                item["matched_categories"] = list(cats)
            normalized.append(item)
        return normalized
    engine = NatureFastEngine(
        query_builder=query_builder, transport=transport, normalizer=normalizer,
        valid_categories=("lakes", "rivers", "forests", "peaks"),
        selector_counts={"lakes": 2, "rivers": 4, "forests": 5, "peaks": 2},
        clock=clock, sleep_fn=clock.advance, random_fn=lambda: 0.0,
        **settings,
    )
    return engine, clock, transport


def record(name, result, transport, simulated_elapsed_ms):
    return {
        "scenario": name,
        "strategy": result.telemetry.strategy,
        "upstream_requests": result.telemetry.upstream_requests,
        "retries": result.telemetry.retries,
        "simulated_elapsed_ms": round(simulated_elapsed_ms, 2),
        "cache_status": result.telemetry.cache_status,
        "completeness": result.completeness,
        "returned_features": len(result.features),
    }


def run():
    results = []
    # 1. Exact cache hit: measure the second request only.
    engine, clock, transport = build([[feature()]])
    engine.search(lat=30.835, lon=76.935, radius_m=5000, categories=["lakes"])
    start, n0 = clock(), transport.calls
    r = engine.search(lat=30.835, lon=76.935, radius_m=5000, categories=["lakes"])
    results.append(record("exact_cache_hit", r, transport, (clock() - start) * 1000))

    # 2. Healthy small combined-query success.
    cats = ("lakes", "peaks")
    engine, clock, transport = build([[feature(osm_id=2, categories=("lakes",)), feature(osm_id=3, categories=("peaks",))]])
    start = clock()
    r = engine.search(lat=30.835, lon=76.935, radius_m=3000, categories=cats)
    results.append(record("small_combined_success", r, transport, (clock() - start) * 1000))

    # 3. Large four-category search uses lightweight-first staged requests.
    engine, clock, transport = build([
        [feature("way", 4, categories=("lakes",))], [feature("node", 5, categories=("peaks",))],
        [feature("way", 6, categories=("rivers",))], [feature("relation", 7, categories=("forests",))],
    ])
    start = clock()
    r = engine.search(lat=30.835, lon=76.935, radius_m=10_000, categories=("lakes", "rivers", "forests", "peaks"))
    results.append(record("large_four_category_staged", r, transport, (clock() - start) * 1000))

    # 4. Combined timeout retries once, then falls back to category queries under one deadline.
    engine, clock, transport = build([TimeoutError("simulated timeout"), TimeoutError("simulated timeout"),
        [feature(osm_id=8, categories=("lakes",))], [feature(osm_id=9, categories=("peaks",))]],
        max_retries=1, max_upstream_requests=5)
    start = clock()
    r = engine.search(lat=30.835, lon=76.935, radius_m=3000, categories=("lakes", "peaks"))
    results.append(record("combined_timeout_then_fallback", r, transport, (clock() - start) * 1000))

    # 5. Partial-category failure with request budget deliberately capped at four calls.
    engine, clock, transport = build([
        [feature(osm_id=10, categories=("lakes",))], [feature(osm_id=11, categories=("peaks",))],
        (503, [], {}), (503, [], {}), (503, [], {}),
    ], max_upstream_requests=4, max_retries=1, circuit_failure_threshold=10)
    start = clock()
    r = engine.search(lat=30.835, lon=76.935, radius_m=10_000, categories=("lakes", "rivers", "forests", "peaks"))
    results.append(record("partial_category_failure", r, transport, (clock() - start) * 1000))

    # 6. Complete upstream outage.
    engine, clock, transport = build([(503, [], {}), (503, [], {})], max_retries=1)
    start = clock()
    r = engine.search(lat=30.835, lon=76.935, radius_m=3000, categories=("lakes",))
    results.append(record("total_upstream_failure", r, transport, (clock() - start) * 1000))

    # 7. Overlapping-category second request reuses the first search's lake cache.
    engine, clock, transport = build([[feature(osm_id=12, categories=("lakes",)), feature("way", 13, categories=("rivers",))],
                                      [feature(osm_id=14, categories=("peaks",))]])
    engine.search(lat=30.835, lon=76.935, radius_m=5000, categories=("lakes", "rivers"))
    start, n0 = clock(), transport.calls
    r = engine.search(lat=30.835, lon=76.935, radius_m=5000, categories=("lakes", "peaks"))
    results.append(record("overlapping_category_cache", r, transport, (clock() - start) * 1000))
    results[-1]["requests_this_search"] = transport.calls - n0

    # 8. Transport honors a 2 s deadline; the second request is never launched after expiry.
    engine, clock, transport = build([(504, [], {}), [feature(osm_id=15)]], duration=20,
                                     deadline_seconds=2, per_request_timeout_seconds=2, max_retries=1)
    start = clock()
    r = engine.search(lat=30.835, lon=76.935, radius_m=3000, categories=("lakes",))
    results.append(record("hard_deadline", r, transport, (clock() - start) * 1000))
    assert r.telemetry.total_elapsed_ms <= 2000.01
    assert transport.calls <= 1

    print(json.dumps({"timing_note": "Simulated milliseconds from FakeClock; not live Overpass measurements.",
                      "scenarios": results}, indent=2))
    return results


if __name__ == "__main__":
    run()
