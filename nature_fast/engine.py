from __future__ import annotations

import math
import random
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

RETRYABLE_STATUS_CODES = {408, 429, 502, 503, 504}
EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 coordinates, in metres."""
    for label, lat, lon in (("first", lat1, lon1), ("second", lat2, lon2)):
        if not (-90 <= float(lat) <= 90):
            raise ValueError(f"{label} latitude must be in [-90, 90]")
        if not (-180 <= float(lon) <= 180):
            raise ValueError(f"{label} longitude must be in [-180, 180]")
    if float(lat1) == float(lat2) and float(lon1) == float(lon2):
        return 0.0
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlambda = math.radians(float(lon2) - float(lon1))
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, max(0.0, a))))


@dataclass(frozen=True)
class NormalizedSearchRequest:
    lat: float
    lon: float
    radius_m: int
    categories: tuple[str, ...]
    limit: int = 50
    schema_version: str = "nature-fast-v1"

    @classmethod
    def create(
        cls,
        lat: float,
        lon: float,
        radius_m: int,
        categories: Iterable[str],
        limit: int = 50,
        valid_categories: Iterable[str] | None = None,
        schema_version: str = "nature-fast-v1",
    ) -> "NormalizedSearchRequest":
        try:
            lat_f, lon_f = float(lat), float(lon)
            radius_i, limit_i = int(radius_m), int(limit)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("lat, lon, radius_m, and limit must be numeric") from exc
        if not math.isfinite(lat_f) or not -90.0 <= lat_f <= 90.0:
            raise ValueError("lat must be finite and in [-90, 90]")
        if not math.isfinite(lon_f) or not -180.0 <= lon_f <= 180.0:
            raise ValueError("lon must be finite and in [-180, 180]")
        if radius_i <= 0 or radius_i > 50_000:
            raise ValueError("radius_m must be in (0, 50000]")
        if limit_i < 1 or limit_i > 5000:
            raise ValueError("limit must be in [1, 5000]")
        cats = tuple(sorted({str(c).strip().lower() for c in categories if str(c).strip()}))
        if not cats:
            raise ValueError("at least one terrain category is required")
        if valid_categories is not None:
            valid = {str(c).strip().lower() for c in valid_categories}
            invalid = sorted(set(cats) - valid)
            if invalid:
                raise ValueError(f"unknown terrain categories: {', '.join(invalid)}")
        if not schema_version:
            raise ValueError("schema_version must not be empty")
        # Six decimal places removes float representation noise (~0.11 m), not spatially meaningful distance.
        return cls(round(lat_f, 6), round(lon_f, 6), radius_i, cats, limit_i, schema_version)

    def exact_cache_key(self) -> tuple[Any, ...]:
        return (self.schema_version, f"{self.lat:.6f}", f"{self.lon:.6f}", self.radius_m, self.categories, self.limit)

    def category_cache_key(self, category: str) -> tuple[Any, ...]:
        return (self.schema_version, f"{self.lat:.6f}", f"{self.lon:.6f}", category)


@dataclass
class SearchTelemetry:
    total_elapsed_ms: float = 0.0
    cache_lookup_ms: float = 0.0
    upstream_requests: int = 0
    retries: int = 0
    backoff_wait_ms: float = 0.0
    http_durations_ms: list[float] = field(default_factory=list)
    cache_status: str = "MISS"
    strategy: str = "UNPLANNED"
    planner_reason: str = ""
    circuit_breaker_state: str = "CLOSED"
    completed_categories: list[str] = field(default_factory=list)
    failed_categories: dict[str, str] = field(default_factory=dict)
    completeness: str = "FAILED"


@dataclass
class SearchOutcome:
    features: list[dict[str, Any]]
    completeness: str
    completed_categories: list[str]
    failed_categories: dict[str, str]
    telemetry: SearchTelemetry
    error_message: str | None = None
    total_candidates: int = 0
    uncertain_features: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _CacheEntry:
    value: Any
    expires_at: float
    radius_m: int | None = None


class SearchCache:
    """Thread-safe bounded LRU/TTL cache with exact and per-category levels."""

    def __init__(self, max_entries: int = 512, ttl_seconds: float = 900.0, clock: Callable[[], float] = time.monotonic):
        if max_entries < 1 or ttl_seconds <= 0:
            raise ValueError("max_entries and ttl_seconds must be positive")
        self.max_entries, self.ttl_seconds, self.clock = max_entries, ttl_seconds, clock
        self._l1: OrderedDict[tuple[Any, ...], _CacheEntry] = OrderedDict()
        self._l2: OrderedDict[tuple[Any, ...], list[_CacheEntry]] = OrderedDict()
        self._lock = threading.RLock()
        self.exact_hits = self.exact_misses = self.category_hits = self.category_misses = 0

    def _prune_l1(self, now: float) -> None:
        for key in list(self._l1):
            if self._l1[key].expires_at <= now:
                del self._l1[key]

    def _prune_l2(self, now: float) -> None:
        for key in list(self._l2):
            live = [e for e in self._l2[key] if e.expires_at > now]
            if live:
                self._l2[key] = live
            else:
                del self._l2[key]

    def _bound(self) -> None:
        while len(self._l1) > self.max_entries:
            self._l1.popitem(last=False)
        while len(self._l2) > self.max_entries:
            self._l2.popitem(last=False)

    def get_exact(self, key: tuple[Any, ...]) -> list[dict[str, Any]] | None:
        with self._lock:
            now = self.clock()
            self._prune_l1(now)
            entry = self._l1.get(key)
            if entry is None:
                self.exact_misses += 1
                return None
            self._l1.move_to_end(key)
            self.exact_hits += 1
            return [dict(f) for f in entry.value]

    def put_exact(self, key: tuple[Any, ...], features: list[dict[str, Any]], completeness: str) -> None:
        if completeness != "COMPLETE":
            return
        with self._lock:
            now = self.clock()
            self._l1[key] = _CacheEntry([dict(f) for f in features], now + self.ttl_seconds)
            self._l1.move_to_end(key)
            self._bound()

    def get_category(self, key: tuple[Any, ...], radius_m: int) -> list[dict[str, Any]] | None:
        with self._lock:
            now = self.clock()
            self._prune_l2(now)
            entries = self._l2.get(key)
            if not entries:
                self.category_misses += 1
                return None
            # Prefer the smallest valid superset: avoids filtering a much larger cached search if possible.
            candidates = [e for e in entries if e.radius_m is not None and e.radius_m >= radius_m and e.expires_at > now]
            if not candidates:
                self.category_misses += 1
                return None
            chosen = min(candidates, key=lambda e: int(e.radius_m or 0))
            self._l2.move_to_end(key)
            self.category_hits += 1
            return [dict(f) for f in chosen.value]

    def put_category(self, key: tuple[Any, ...], radius_m: int, features: list[dict[str, Any]]) -> None:
        with self._lock:
            now = self.clock()
            entry = _CacheEntry([dict(f) for f in features], now + self.ttl_seconds, radius_m)
            entries = [e for e in self._l2.get(key, []) if e.radius_m != radius_m and e.expires_at > now]
            entries.append(entry)
            # Bound radius variants per category key as well as the number of L2 keys.
            entries.sort(key=lambda e: int(e.radius_m or 0))
            entries = entries[-4:]
            self._l2[key] = entries
            self._l2.move_to_end(key)
            self._bound()


class CircuitBreaker:
    """Thread-safe CLOSED/OPEN/HALF_OPEN breaker; only one half-open probe at a time."""

    def __init__(self, threshold: int = 4, cooldown_seconds: float = 45.0, clock: Callable[[], float] = time.monotonic):
        if threshold < 1 or cooldown_seconds <= 0:
            raise ValueError("threshold and cooldown_seconds must be positive")
        self.threshold, self.cooldown_seconds, self.clock = threshold, cooldown_seconds, clock
        self._lock = threading.RLock()
        self._state = "CLOSED"
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == "OPEN" and self._opened_at is not None and self.clock() - self._opened_at >= self.cooldown_seconds:
                self._state = "HALF_OPEN"
                self._probe_in_flight = False
            return self._state

    def allow_request(self) -> bool:
        with self._lock:
            state = self.state
            if state == "OPEN":
                return False
            if state == "HALF_OPEN":
                if self._probe_in_flight:
                    return False
                self._probe_in_flight = True
            return True

    def record_success(self) -> None:
        with self._lock:
            self._state = "CLOSED"
            self._consecutive_failures = 0
            self._opened_at = None
            self._probe_in_flight = False

    def record_failure(self, retryable: bool = True) -> None:
        with self._lock:
            self._probe_in_flight = False
            if self._state == "HALF_OPEN":
                self._state = "OPEN"
                self._opened_at = self.clock()
                self._consecutive_failures = self.threshold
                return
            if not retryable:
                return
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.threshold:
                self._state = "OPEN"
                self._opened_at = self.clock()


class UpstreamError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, retry_after: float | None = None, retryable: bool | None = None, stop_search: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.stop_search = stop_search
        self.retryable = (status_code in RETRYABLE_STATUS_CODES if retryable is None and status_code is not None else bool(retryable))
        if status_code == 400:
            self.retryable = False


def _read_feature(feature: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in feature and feature[name] is not None:
            return feature[name]
    return None


def _identity(feature: Mapping[str, Any]) -> tuple[str, str] | None:
    osm_type = _read_feature(feature, "osm_type", "type")
    osm_id = _read_feature(feature, "osm_id", "id")
    if osm_type is None or osm_id is None:
        return None
    return (str(osm_type).lower(), str(osm_id))


def _feature_categories(feature: Mapping[str, Any]) -> set[str]:
    value = _read_feature(feature, "matched_categories", "categories", "terrain_types")
    if value is None:
        value = _read_feature(feature, "terrain_type")
    if value is None:
        return set()
    if isinstance(value, str):
        return {value.strip().lower()} if value.strip() else set()
    try:
        return {str(v).strip().lower() for v in value if str(v).strip()}
    except TypeError:
        return set()


def _merge_features(features: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: OrderedDict[tuple[str, str] | tuple[str, int], dict[str, Any]] = OrderedDict()
    for index, raw in enumerate(features):
        feature = dict(raw)
        identity = _identity(feature) or ("_unidentified", index)
        if identity not in merged:
            merged[identity] = feature
            continue
        existing = merged[identity]
        categories = _feature_categories(existing) | _feature_categories(feature)
        for key, value in feature.items():
            if key not in existing or existing[key] in (None, "", [], {}):
                existing[key] = value
        if categories:
            existing["matched_categories"] = sorted(categories)
            if "terrain_type" in existing and len(categories) > 1:
                existing["terrain_type"] = sorted(categories)[0]
    return list(merged.values())


def _coords(feature: Mapping[str, Any]) -> tuple[float, float] | None:
    lat = _read_feature(feature, "latitude", "lat")
    lon = _read_feature(feature, "longitude", "lon", "lng")
    if lat is None or lon is None:
        center = feature.get("center")
        if isinstance(center, Mapping):
            lat = center.get("lat")
            lon = center.get("lon")
    if lat is None or lon is None:
        return None
    try:
        lat_f, lon_f = float(lat), float(lon)
        if not (-90 <= lat_f <= 90 and -180 <= lon_f <= 180):
            return None
        return lat_f, lon_f
    except (TypeError, ValueError):
        return None


class NatureFastEngine:
    """Reusable engine; project-specific query construction and normalization are injected.

    ``transport(query, timeout_s)`` must honour its timeout and return an object exposing
    ``status_code``, optional ``headers``, and ``json()`` (or the response payload itself).
    ``normalizer(payload, queried_categories)`` returns dictionaries with OSM identity and
    representative coordinates. For correct L2 writes after combined queries, each result
    should include `matched_categories` / `categories`.
    """

    def __init__(
        self,
        *,
        query_builder: Callable[[NormalizedSearchRequest, Sequence[str], int], str],
        transport: Callable[[str, float], Any],
        normalizer: Callable[[Any, Sequence[str]], list[dict[str, Any]]],
        valid_categories: Iterable[str],
        selector_counts: Mapping[str, int],
        deadline_seconds: float = 30.0,
        per_request_timeout_seconds: float = 12.0,
        max_retries: int = 1,
        max_upstream_requests: int = 5,
        cache_ttl_seconds: float = 900.0,
        cache_max_entries: int = 512,
        circuit_failure_threshold: int = 4,
        circuit_cooldown_seconds: float = 45.0,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        random_fn: Callable[[], float] = random.random,
        recent_window: int = 12,
    ):
        if deadline_seconds <= 0 or per_request_timeout_seconds <= 0 or max_upstream_requests < 1 or max_retries < 0:
            raise ValueError("deadline, request timeout, request cap, and retries must be valid positive values")
        self.query_builder, self.transport, self.normalizer = query_builder, transport, normalizer
        self.valid_categories = tuple(sorted({str(c).strip().lower() for c in valid_categories}))
        self.selector_counts = {str(k).lower(): max(0, int(v)) for k, v in selector_counts.items()}
        self.deadline_seconds, self.per_request_timeout_seconds = float(deadline_seconds), float(per_request_timeout_seconds)
        self.max_retries, self.max_upstream_requests = int(max_retries), int(max_upstream_requests)
        self.clock, self.sleep_fn, self.random_fn = clock, sleep_fn, random_fn
        self.cache = SearchCache(cache_max_entries, cache_ttl_seconds, clock)
        self.breaker = CircuitBreaker(circuit_failure_threshold, circuit_cooldown_seconds, clock)
        self._recent = deque(maxlen=max(1, recent_window))
        self._history_lock = threading.RLock()

    def _recent_stats(self) -> tuple[float, float]:
        with self._history_lock:
            if not self._recent:
                return 0.0, 0.0
            return (sum(x[0] for x in self._recent) / len(self._recent), sum(1 for x in self._recent if not x[1]) / len(self._recent))

    def _record_upstream(self, duration_s: float, success: bool) -> None:
        with self._history_lock:
            self._recent.append((duration_s, success))

    def _plan(self, req: NormalizedSearchRequest, uncached: Sequence[str], remaining: float) -> tuple[str, str, float]:
        if remaining < 1.0:
            return "DEADLINE_EXHAUSTED", "Less than 1 second remains in the shared search deadline.", 0.0
        if not uncached:
            return "CATEGORY_CACHE_COMPOSITE", "All requested categories were satisfied by the category cache.", 0.0
        state = self.breaker.state
        if state == "OPEN":
            return "CIRCUIT_OPEN_CACHE_ONLY", "Upstream circuit is OPEN; use cached categories only.", 0.0
        avg_latency, error_rate = self._recent_stats()
        area_km2 = math.pi * ((req.radius_m / 1000.0) ** 2)
        selectors = sum(self.selector_counts.get(c, 1) for c in uncached)
        cost = 0.08 * area_km2 + 1.5 * selectors + 2.0 * max(0.0, avg_latency - 3.0) + 25.0 * error_rate
        if len(uncached) == 1 or cost >= 38.0 or (req.radius_m > 7500 and len(uncached) >= 3) or state == "HALF_OPEN" or error_rate >= 0.40:
            reason = f"Staged queries selected: uncached_categories={len(uncached)}, cost={cost:.2f}, radius_m={req.radius_m}, circuit={state}, recent_error_rate={error_rate:.2f}."
            return "STAGED_CATEGORY_QUERIES", reason, cost
        if 1 < len(uncached) <= 4:
            return "COMBINED_QUERY", f"Combined query selected: estimated cost={cost:.2f} (<38), upstream is not OPEN, and {len(uncached)} categories are uncached.", cost
        return "STAGED_CATEGORY_QUERIES", f"Staged query selected because {len(uncached)} categories are uncached.", cost

    def _call_stage(
        self,
        req: NormalizedSearchRequest,
        categories: Sequence[str],
        deadline: float,
        telemetry: SearchTelemetry,
        allow_retries: bool = True,
    ) -> list[dict[str, Any]]:
        last_error: UpstreamError | None = None
        attempt = 0
        effective_max_retries = self.max_retries if allow_retries else 0
        while attempt <= effective_max_retries:
            remaining = deadline - self.clock()
            if remaining < 0.75:
                raise UpstreamError("Search deadline exhausted before starting request", retryable=False, stop_search=True)
            if telemetry.upstream_requests >= self.max_upstream_requests:
                raise UpstreamError("Search upstream-request budget exhausted", retryable=False, stop_search=True)
            if not self.breaker.allow_request():
                raise UpstreamError("Circuit breaker is OPEN; request skipped", retryable=False, stop_search=True)
            request_timeout = min(self.per_request_timeout_seconds, remaining)
            try:
                query = self.query_builder(req, categories, max(1, int(request_timeout - 1)))
            except Exception as exc:
                self.breaker.record_failure(False)
                raise UpstreamError(f"Query construction failed: {type(exc).__name__}: {exc}",
                                    retryable=False, stop_search=True) from exc
            # Query construction is normally cheap, but it must not consume the remaining budget
            # and then silently launch a request after the shared deadline.
            remaining = deadline - self.clock()
            if remaining < 0.75:
                self.breaker.record_failure(False)
                raise UpstreamError("Search deadline exhausted while building query", retryable=False, stop_search=True)
            request_timeout = min(request_timeout, remaining)
            before = self.clock()
            duration_recorded = False
            telemetry.upstream_requests += 1
            try:
                response = self.transport(query, request_timeout)
                elapsed = max(0.0, self.clock() - before)
                telemetry.http_durations_ms.append(elapsed * 1000.0)
                duration_recorded = True
                status = getattr(response, "status_code", 200)
                headers = getattr(response, "headers", {}) or {}
                if status < 200 or status >= 300:
                    retry_after = _parse_retry_after(headers.get("Retry-After") or headers.get("retry-after"))
                    retryable = status in RETRYABLE_STATUS_CODES
                    err = UpstreamError(f"Overpass HTTP {status}", status, retry_after, retryable)
                    raise err
                payload = response.json() if callable(getattr(response, "json", None)) else response
                features = self.normalizer(payload, categories)
                self._record_upstream(elapsed, True)
                self.breaker.record_success()
                out_features = []
                for f in features:
                    feat_dict = dict(f)
                    if "upstream_query_radius_m" not in feat_dict and "upstream_query_radius_m" in f:
                        feat_dict["upstream_query_radius_m"] = f["upstream_query_radius_m"]
                    out_features.append(feat_dict)
                return out_features
            except UpstreamError as exc:
                elapsed = max(0.0, self.clock() - before)
                if not duration_recorded:
                    telemetry.http_durations_ms.append(elapsed * 1000.0)
                self._record_upstream(elapsed, False)
                self.breaker.record_failure(exc.retryable)
                last_error = exc
            except Exception as exc:
                elapsed = max(0.0, self.clock() - before)
                if not duration_recorded:
                    telemetry.http_durations_ms.append(elapsed * 1000.0)
                self._record_upstream(elapsed, False)
                self.breaker.record_failure(True)
                last_error = UpstreamError(f"{type(exc).__name__}: {exc}", retryable=True)
            if last_error is None or not last_error.retryable or attempt >= effective_max_retries:
                raise last_error or UpstreamError("Unknown upstream error", retryable=False)
            remaining = deadline - self.clock()
            backoff = last_error.retry_after if last_error.retry_after is not None else min(4.0, 0.75 * (2 ** attempt)) * (1.0 + max(0.0, min(1.0, self.random_fn())) * 0.25)
            backoff = max(0.0, backoff)
            if backoff + 0.75 > remaining:
                raise UpstreamError(f"Retry skipped: {backoff:.2f}s backoff does not fit remaining deadline",
                                    status_code=last_error.status_code, retry_after=backoff,
                                    retryable=False, stop_search=False)
            self.sleep_fn(backoff)
            telemetry.backoff_wait_ms += backoff * 1000.0
            telemetry.retries += 1
            attempt += 1
        raise last_error or UpstreamError("Upstream stage failed", retryable=False)

    def search(self, *, lat: float, lon: float, radius_m: int, categories: Iterable[str], limit: int = 50) -> SearchOutcome:
        wall_start = self.clock()
        deadline = wall_start + self.deadline_seconds
        telemetry = SearchTelemetry()
        try:
            req = NormalizedSearchRequest.create(lat, lon, radius_m, categories, limit, self.valid_categories)
        except ValueError as exc:
            telemetry.total_elapsed_ms = max(0.0, self.clock() - wall_start) * 1000.0
            return SearchOutcome([], "FAILED", [], {"request": str(exc)}, telemetry, str(exc))

        cache_started = self.clock()
        exact = self.cache.get_exact(req.exact_cache_key())
        if exact is not None:
            telemetry.cache_lookup_ms = max(0.0, self.clock() - cache_started) * 1000.0
            telemetry.cache_status, telemetry.strategy = "EXACT_HIT", "EXACT_CACHE_HIT"
            telemetry.planner_reason = "A complete exact-search cache entry satisfied this request."
            telemetry.completed_categories = list(req.categories)
            telemetry.completeness = "COMPLETE"
            telemetry.total_elapsed_ms = max(0.0, self.clock() - wall_start) * 1000.0
            telemetry.circuit_breaker_state = self.breaker.state
            return SearchOutcome(exact[:req.limit], "COMPLETE", list(req.categories), {}, telemetry, total_candidates=len(exact))

        cached_by_category: dict[str, list[dict[str, Any]]] = {}
        uncached: list[str] = []
        uncertain_candidates: list[dict[str, Any]] = []
        for category in req.categories:
            found = self.cache.get_category(req.category_cache_key(category), req.radius_m)
            if found is None:
                uncached.append(category)
            else:
                # Radius filter is deliberately local; these are representative-point distances.
                filtered = []
                for item in found:
                    item_copy = dict(item)
                    point = _coords(item_copy)
                    if point is None:
                        continue
                    dist = haversine_m(req.lat, req.lon, point[0], point[1])
                    upstream_rad = item_copy.get("upstream_query_radius_m")
                    osm_type = str(_read_feature(item_copy, "osm_type", "type") or "").lower()
                    geom_type = str(item_copy.get("geometry_type") or ("node_point" if osm_type == "node" else f"{osm_type}_center"))

                    if dist <= req.radius_m:
                        item_copy["center_distance_m"] = dist
                        item_copy["original_center_distance_m"] = dist
                        item_copy["spatial_status"] = "VERIFIED_INSIDE"
                        if "nearest_geometry_dist_m" in item_copy:
                            item_copy["distance_m"] = float(item_copy["nearest_geometry_dist_m"])
                            item_copy["distance_method"] = "exact_nearest_geometry"
                        elif osm_type == "node" or geom_type == "node_point":
                            item_copy["distance_m"] = dist
                            item_copy["distance_method"] = "exact_node_point"
                        else:
                            item_copy["distance_m"] = dist
                            item_copy["distance_method"] = "haversine_representative_center"
                        filtered.append(item_copy)
                    elif upstream_rad is not None and upstream_rad <= req.radius_m:
                        if osm_type in ("way", "relation") or geom_type in ("way_center", "relation_center"):
                            item_copy["center_distance_m"] = dist
                            item_copy["original_center_distance_m"] = dist
                            item_copy["spatial_status"] = "EXTENDED_GEOMETRY_INTERSECTING"
                            item_copy["is_extended_geometry"] = True
                            raw_b = item_copy.get("bounds")
                            b_dist = None
                            if raw_b is not None:
                                try:
                                    min_l, min_o = float(raw_b["minlat"]), float(raw_b["minlon"])
                                    max_l, max_o = float(raw_b["maxlat"]), float(raw_b["maxlon"])
                                    n_lat = max(min_l, min(req.lat, max_l))
                                    n_lon = max(min_o, min(req.lon, max_o))
                                    b_dist = haversine_m(req.lat, req.lon, n_lat, n_lon)
                                except Exception:
                                    b_dist = None
                            if "nearest_geometry_dist_m" in item_copy:
                                item_copy["distance_m"] = float(item_copy["nearest_geometry_dist_m"])
                                item_copy["distance_method"] = "exact_nearest_geometry"
                            elif b_dist is not None:
                                item_copy["bbox_min_distance_m"] = b_dist
                                item_copy["distance_m"] = b_dist
                                item_copy["distance_method"] = "extended_geometry_bbox_lower_bound"
                            else:
                                item_copy["distance_m"] = min(dist, float(req.radius_m))
                                item_copy["distance_method"] = "extended_geometry_upstream_confirmed"
                            filtered.append(item_copy)
                    else:
                        # Superset cache reuse (upstream_rad > req.radius_m)
                        raw_bounds = item_copy.get("bounds")
                        bounds = None
                        if isinstance(raw_bounds, (list, tuple)) and len(raw_bounds) == 4:
                            bounds = raw_bounds
                        elif isinstance(raw_bounds, dict):
                            try:
                                bounds = (float(raw_bounds["minlat"]), float(raw_bounds["minlon"]), float(raw_bounds["maxlat"]), float(raw_bounds["maxlon"]))
                            except (KeyError, TypeError, ValueError):
                                bounds = None

                        bbox_dist = None
                        bbox_outside = False
                        if bounds is not None:
                            try:
                                minlat, minlon, maxlat, maxlon = bounds
                                nearest_lat = max(minlat, min(req.lat, maxlat))
                                nearest_lon = max(minlon, min(req.lon, maxlon))
                                bbox_dist = haversine_m(req.lat, req.lon, nearest_lat, nearest_lon)
                                if bbox_dist > req.radius_m:
                                    bbox_outside = True
                            except Exception:
                                pass

                        if not bbox_outside:
                            item_copy["center_distance_m"] = dist
                            item_copy["original_center_distance_m"] = dist
                            item_copy["distance_m"] = bbox_dist if bbox_dist is not None else dist
                            if bbox_dist is not None:
                                item_copy["bbox_min_distance_m"] = bbox_dist
                            item_copy["spatial_status"] = "UNCERTAIN_CACHE_REUSE"
                            item_copy["distance_method"] = "uncertain_cache_reuse"
                            uncertain_candidates.append(item_copy)
                cached_by_category[category] = filtered
        telemetry.cache_lookup_ms = max(0.0, self.clock() - cache_started) * 1000.0
        telemetry.cache_status = "PARTIAL_HIT" if cached_by_category and uncached else ("CATEGORY_HIT" if cached_by_category else "MISS")
        telemetry.circuit_breaker_state = self.breaker.state

        strategy, reason, _cost = self._plan(req, uncached, deadline - self.clock())
        telemetry.strategy, telemetry.planner_reason = strategy, reason
        failed: dict[str, str] = {}
        succeeded: set[str] = set(cached_by_category)
        collected: list[dict[str, Any]] = [f for values in cached_by_category.values() for f in values]
        # All cache hits already satisfy their own category; an open breaker only prevents uncached work.
        if strategy == "CIRCUIT_OPEN_CACHE_ONLY":
            for category in uncached:
                failed[category] = "Circuit breaker OPEN; upstream request skipped"
        elif strategy == "DEADLINE_EXHAUSTED":
            for category in uncached:
                failed[category] = "Search deadline exhausted before request"
        elif uncached:
            if strategy == "COMBINED_QUERY":
                try:
                    combined = self._call_stage(req, uncached, deadline, telemetry)
                    collected.extend(combined)
                    # Only cache per-category data when the normalizer identifies membership.
                    for category in uncached:
                        # Do not poison L2 when the normalizer cannot attribute combined-query
                        # features to their matching terrain categories. Exact L1 remains safe.
                        relevant = [f for f in combined if category in _feature_categories(f)]
                        if relevant or all(_feature_categories(f) for f in combined):
                            self._cache_category(req, category, relevant)
                        succeeded.add(category)
                except UpstreamError as exc:
                    # Permanent query errors (notably HTTP 400) are not retried or fanned out.
                    if exc.status_code == 400 or (exc.stop_search and "deadline exhausted" in str(exc).lower()):
                        for category in uncached:
                            failed[category] = str(exc)
                    # Preserve a specific failure reason if the shared deadline/request budget forbids fallback.
                    elif deadline - self.clock() >= 0.75 and telemetry.upstream_requests < self.max_upstream_requests and self.breaker.state != "OPEN":
                        telemetry.strategy = "STAGED_CATEGORY_QUERIES_FALLBACK"
                        telemetry.planner_reason += f" Combined stage failed ({exc}); fell back under the same deadline and request budget."
                        fallback_categories = sorted(uncached, key=lambda c: (self.selector_counts.get(c, 1), c))
                        for index, category in enumerate(fallback_categories):
                            remaining_cats = len(fallback_categories) - 1 - index
                            self._run_category_stage(
                                req, category, deadline, telemetry, collected, succeeded, failed,
                                remaining_count=remaining_cats, is_probe=False,
                            )
                            if self.breaker.state == "OPEN":
                                for remaining_category in fallback_categories[index + 1:]:
                                    failed[remaining_category] = "Circuit breaker OPEN; upstream request skipped"
                                break
                            if category in failed and _must_stop_after_error(failed[category]):
                                for remaining_category in fallback_categories[index + 1:]:
                                    failed[remaining_category] = f"Aborted after upstream stop condition: {failed[category]}"
                                break
                    else:
                        for category in uncached:
                            failed[category] = str(exc)
            else:
                is_half_open = (self.breaker.state == "HALF_OPEN")
                ordered_categories = sorted(uncached, key=lambda c: (self.selector_counts.get(c, 1), c))
                for index, category in enumerate(ordered_categories):
                    remaining_cats = len(ordered_categories) - 1 - index
                    is_probe = is_half_open and (index == 0)
                    self._run_category_stage(
                        req, category, deadline, telemetry, collected, succeeded, failed,
                        remaining_count=remaining_cats, is_probe=is_probe,
                    )
                    if self.breaker.state == "OPEN":
                        for remaining_category in ordered_categories[index + 1:]:
                            failed[remaining_category] = "Circuit breaker OPEN; upstream request skipped"
                        break
                    if category in failed and _must_stop_after_error(failed[category]):
                        for remaining_category in ordered_categories[index + 1:]:
                            failed[remaining_category] = f"Aborted after upstream stop condition: {failed[category]}"
                        break

        all_features = self._filter_and_sort(req, collected, apply_limit=False)
        total_candidates = len(all_features)
        features = all_features[:req.limit]
        # A requested category counts successful only if an upstream stage or cache satisfied it.
        completed = [c for c in req.categories if c in succeeded]
        for category in req.categories:
            if category not in succeeded and category not in failed:
                failed[category] = "Category was not queried before deadline/request budget was exhausted"
        if len(completed) == len(req.categories):
            completeness = "COMPLETE"
        elif completed:
            completeness = "PARTIAL"
        else:
            completeness = "FAILED"
            features = []
            total_candidates = 0
        telemetry.completed_categories = completed
        telemetry.failed_categories = dict(failed)
        telemetry.completeness = completeness
        telemetry.circuit_breaker_state = self.breaker.state
        telemetry.total_elapsed_ms = max(0.0, self.clock() - wall_start) * 1000.0
        if completeness == "COMPLETE":
            self.cache.put_exact(req.exact_cache_key(), features, completeness)
        error = None if completeness != "FAILED" else "; ".join(f"{k}: {v}" for k, v in failed.items()) or "No requested category returned results"
        uncertain_features = _merge_features(uncertain_candidates)
        return SearchOutcome(features, completeness, completed, failed, telemetry, error, total_candidates=total_candidates, uncertain_features=uncertain_features)

    def _run_category_stage(
        self,
        req: NormalizedSearchRequest,
        category: str,
        deadline: float,
        telemetry: SearchTelemetry,
        collected: list[dict[str, Any]],
        succeeded: set[str],
        failed: dict[str, str],
        remaining_count: int = 0,
        is_probe: bool = False,
    ) -> None:
        if self.clock() >= deadline or telemetry.upstream_requests >= self.max_upstream_requests:
            failed[category] = "Shared search deadline or request budget exhausted"
            return
        if self.breaker.state == "OPEN":
            failed[category] = "Circuit breaker OPEN; upstream request skipped"
            return
        # If other categories are still waiting to be queried, do not allow retries on this category
        # if doing so would starve the remaining categories of deadline.
        # Probes in HALF_OPEN are strictly single-attempt.
        remaining_time = deadline - self.clock()
        allow_retries = (not is_probe) and (
            remaining_count == 0 or remaining_time >= (remaining_count + 1) * min(3.0, self.per_request_timeout_seconds)
        )
        try:
            features = self._call_stage(req, [category], deadline, telemetry, allow_retries=allow_retries)
            categorized = []
            for raw in features:
                feature = dict(raw)
                cats = _feature_categories(feature)
                cats.add(category)
                feature["matched_categories"] = sorted(cats)
                categorized.append(feature)
            # Cache the full radius-filtered normalized feature list before the user limit.
            prepared = self._filter_and_sort(req, categorized, apply_limit=False)
            self._cache_category(req, category, prepared)
            collected.extend(prepared)
            succeeded.add(category)
        except UpstreamError as exc:
            failed[category] = f"Recovery probe failed: {exc}" if is_probe else str(exc)

    def _cache_category(self, req: NormalizedSearchRequest, category: str, features: list[dict[str, Any]]) -> None:
        category_features = []
        for raw in features:
            feature = dict(raw)
            if category not in _feature_categories(feature):
                # Safe for per-category calls: the successful query was explicitly for this category.
                cats = _feature_categories(feature)
                cats.add(category)
                feature["matched_categories"] = sorted(cats)
            feature["upstream_query_radius_m"] = req.radius_m
            category_features.append(feature)
        self.cache.put_category(req.category_cache_key(category), req.radius_m, category_features)

    def _filter_and_sort(self, req: NormalizedSearchRequest, features: Sequence[dict[str, Any]], *, apply_limit: bool = True) -> list[dict[str, Any]]:
        accepted: list[dict[str, Any]] = []
        for raw in features:
            feature = dict(raw)
            point = _coords(feature)
            if point is None:
                # A feature without a representative coordinate cannot be radius-validated safely.
                continue
            distance = haversine_m(req.lat, req.lon, point[0], point[1])
            osm_type = str(_read_feature(feature, "osm_type", "type") or "").lower()
            geom_type = str(feature.get("geometry_type") or ("node_point" if osm_type == "node" else f"{osm_type}_center"))
            upstream_radius = feature.get("upstream_query_radius_m")

            if distance <= req.radius_m:
                feature["center_distance_m"] = distance
                feature["original_center_distance_m"] = distance
                feature["spatial_status"] = "VERIFIED_INSIDE"
                if "nearest_geometry_dist_m" in feature:
                    feature["distance_m"] = float(feature["nearest_geometry_dist_m"])
                    feature["distance_method"] = "exact_nearest_geometry"
                elif osm_type == "node" or geom_type == "node_point":
                    feature["distance_m"] = distance
                    feature["distance_method"] = "exact_node_point"
                else:
                    feature["distance_m"] = distance
                    feature["distance_method"] = "haversine_representative_center"
                accepted.append(feature)
            else:
                # Representative center lies outside radius_m
                raw_bounds = feature.get("bounds")
                bounds = None
                if isinstance(raw_bounds, (list, tuple)) and len(raw_bounds) == 4:
                    bounds = raw_bounds
                elif isinstance(raw_bounds, dict):
                    try:
                        bounds = (float(raw_bounds["minlat"]), float(raw_bounds["minlon"]), float(raw_bounds["maxlat"]), float(raw_bounds["maxlon"]))
                    except (KeyError, TypeError, ValueError):
                        bounds = None

                bbox_dist = None
                bbox_intersects = False
                if bounds is not None:
                    try:
                        minlat, minlon, maxlat, maxlon = bounds
                        nearest_lat = max(minlat, min(req.lat, maxlat))
                        nearest_lon = max(minlon, min(req.lon, maxlon))
                        bbox_dist = haversine_m(req.lat, req.lon, nearest_lat, nearest_lon)
                        if bbox_dist <= req.radius_m:
                            bbox_intersects = True
                    except Exception:
                        bbox_intersects = False

                is_extended = osm_type in ("way", "relation") or geom_type in ("way_center", "relation_center")

                if is_extended and (bbox_intersects or (upstream_radius is not None and upstream_radius <= req.radius_m)):
                    # Extended geometry verified intersecting by bounding box OR explicit upstream provenance
                    feature["center_distance_m"] = distance
                    feature["original_center_distance_m"] = distance
                    feature["spatial_status"] = "EXTENDED_GEOMETRY_INTERSECTING"
                    feature["is_extended_geometry"] = True
                    if "nearest_geometry_dist_m" in feature:
                        feature["distance_m"] = float(feature["nearest_geometry_dist_m"])
                        feature["distance_method"] = "exact_nearest_geometry"
                    elif bbox_dist is not None:
                        feature["bbox_min_distance_m"] = bbox_dist
                        feature["distance_m"] = bbox_dist
                        feature["distance_method"] = "extended_geometry_bbox_lower_bound"
                    else:
                        feature["distance_m"] = min(distance, float(req.radius_m))
                        feature["distance_method"] = "extended_geometry_upstream_confirmed"
                    accepted.append(feature)
                elif not is_extended and distance <= req.radius_m + 15.0:
                    # Point node within spherical/ellipsoidal boundary uncertainty
                    feature["distance_m"] = distance
                    feature["center_distance_m"] = distance
                    feature["original_center_distance_m"] = distance
                    feature["spatial_status"] = "BOUNDARY_UNCERTAIN"
                    feature["distance_method"] = "boundary_uncertain"
                    accepted.append(feature)
        deduped = _merge_features(accepted)
        deduped.sort(key=lambda f: (float(f.get("distance_m", math.inf)), str(_read_feature(f, "osm_type", "type") or ""), str(_read_feature(f, "osm_id", "id") or "")))
        return deduped[:req.limit] if apply_limit else deduped



def _must_stop_after_error(message: str) -> bool:
    """Whether retry/fallback orchestration must stop after this failure."""
    return message.startswith((
        "Overpass HTTP 400",
        "Search deadline exhausted",
        "Search upstream-request budget exhausted",
        "Query construction failed:",
    ))

def _parse_retry_after(value: Any) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
        return max(0.0, parsed) if math.isfinite(parsed) else None
    except (TypeError, ValueError):
        # HTTP-date forms are intentionally not parsed in this minimal implementation.
        return None
