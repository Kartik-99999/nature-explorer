"""On-demand safe geometry resolution service for uncertain candidates in Nature Explorer.

Implements safe, user-triggered, single-element geometry probes to verify whether
an uncertain candidate (e.g. from wider-radius cache reuse or bounding box overlap)
actually enters the query search radius.

Guarantees:
- User-triggered only (never automatic on page load or background poll).
- Concurrency-safe: Single-probe lock prevents parallel or concurrent requests.
- Service-protection safe: Strictly respects Overpass circuit breaker and cooldown.
- Element validation: Strict type ('way', 'relation', 'node') and ID validation.
- Complexity safeguards: Declines large regional relations (>25km span) to protect server.
- Bounded resources: 5-second server timeout, 1MB max response size, 8s socket timeout.
- Inconclusive safety: Failed probes retain candidate in uncertainty panel without falsely
  claiming the feature is outside or non-existent.
- In-memory TTL caching of geometry and resolution outcomes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import logging
import math
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from nature_fast.engine import CircuitBreaker
from services.geo_accuracy import calculate_haversine_distance_m
from services.nature_fast_adapter import GLOBAL_NATURE_FAST_ENGINE
from services.overpass_client import (
    MAX_SEARCH_RADIUS_KM,
    OverpassClient,
    OverpassConnectionError,
    OverpassError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)

logger = logging.getLogger(__name__)

# Max bounding box diagonal (km) for probing relation geometry safely
MAX_SAFE_RELATION_DIAGONAL_KM: float = 25.0

# Server-side Overpass execution timeout for single element
PROBE_OVERPASS_TIMEOUT_SEC: int = 5

# Client-side socket timeout in seconds
PROBE_SOCKET_TIMEOUT_SEC: float = 8.0

# Server-side Overpass memory limit in bytes (1MB)
PROBE_MAXSIZE_BYTES: int = 1048576

# Cache TTL for probed geometry (1 hour)
PROBE_CACHE_TTL_SEC: float = 3600.0


class GeometryResolutionOutcome(str, Enum):
    """Auditable outcomes of an on-demand geometry resolution attempt."""

    UNRESOLVED = "UNRESOLVED"
    RESOLVED_INSIDE = "RESOLVED_INSIDE"
    RESOLVED_OUTSIDE = "RESOLVED_OUTSIDE"
    FAILED_INCONCLUSIVE = "FAILED_INCONCLUSIVE"
    DECLINED_COMPLEXITY = "DECLINED_COMPLEXITY"
    CIRCUIT_OPEN = "CIRCUIT_OPEN"


@dataclass(frozen=True)
class GeometryResolutionResult:
    """Detailed result envelope for an on-demand geometry resolution action."""

    osm_type: str
    osm_id: int
    outcome: GeometryResolutionOutcome
    measured_min_distance_m: Optional[float]
    query_radius_m: float
    is_verified_inside: bool
    explanation: str
    coordinates_count: int = 0
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    cache_hit: bool = False
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "osm_type": self.osm_type,
            "osm_id": self.osm_id,
            "outcome": self.outcome.value,
            "measured_min_distance_m": (
                round(self.measured_min_distance_m, 2)
                if self.measured_min_distance_m is not None
                else None
            ),
            "query_radius_m": self.query_radius_m,
            "is_verified_inside": self.is_verified_inside,
            "explanation": self.explanation,
            "coordinates_count": self.coordinates_count,
            "timestamp": self.timestamp,
            "cache_hit": self.cache_hit,
            "error": self.error,
        }


def validate_osm_target(osm_type: str, osm_id: Any) -> Tuple[str, int]:
    """Validate that OSM entity type and numeric ID conform to strict specifications.

    Raises:
        ValueError: If osm_type is not 'node', 'way', or 'relation', or osm_id is not positive int.
    """
    if not isinstance(osm_type, str):
        raise ValueError(f"osm_type must be a string, got {type(osm_type).__name__}")
    normalized_type = osm_type.strip().lower()
    if normalized_type not in ("node", "way", "relation"):
        raise ValueError(
            f"Unsupported osm_type '{osm_type}'. Must be 'node', 'way', or 'relation'."
        )

    try:
        numeric_id = int(osm_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"osm_id must be a positive integer, got '{osm_id}'") from exc

    if numeric_id <= 0:
        raise ValueError(f"osm_id must be strictly positive (> 0), got {numeric_id}")

    return normalized_type, numeric_id


class GeometryProbeCache:
    """Thread-safe, TTL-bounded in-memory cache for probed geometries."""

    def __init__(self, ttl_seconds: float = PROBE_CACHE_TTL_SEC, max_entries: int = 256):
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._entries: Dict[str, Tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            if key not in self._entries:
                return None
            ts, val = self._entries[key]
            if time.time() - ts > self._ttl:
                del self._entries[key]
                return None
            return val

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            # Simple eviction if at capacity
            if len(self._entries) >= self._max_entries:
                oldest_key = min(self._entries, key=lambda k: self._entries[k][0])
                del self._entries[oldest_key]
            self._entries[key] = (time.time(), value)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


# Global probe cache and global concurrency lock
GLOBAL_PROBE_CACHE = GeometryProbeCache()
GLOBAL_PROBE_LOCK = threading.Lock()


def build_element_geometry_query(
    osm_type: str,
    osm_id: int,
    timeout_sec: int = PROBE_OVERPASS_TIMEOUT_SEC,
    maxsize_bytes: int = PROBE_MAXSIZE_BYTES,
) -> str:
    """Build a minimal Overpass QL query requesting geometry for a single element."""
    norm_type, num_id = validate_osm_target(osm_type, osm_id)
    if norm_type == "node":
        return f"[out:json][timeout:{timeout_sec}][maxsize:{maxsize_bytes}]; node({num_id}); out;"
    elif norm_type == "way":
        return f"[out:json][timeout:{timeout_sec}][maxsize:{maxsize_bytes}]; way({num_id}); out geom;"
    elif norm_type == "relation":
        # Relations: bound member geometry traversal
        return f"[out:json][timeout:{timeout_sec}][maxsize:{maxsize_bytes}]; relation({num_id}); out geom 100;"
    raise ValueError(f"Unhandled osm_type: {norm_type}")


def extract_coordinates_from_element(element: Dict[str, Any]) -> List[Tuple[float, float]]:
    """Extract flat list of (latitude, longitude) coordinate pairs from an OSM element."""
    coords: List[Tuple[float, float]] = []
    elem_type = element.get("type")

    if elem_type == "node":
        lat = element.get("lat") or element.get("latitude")
        lon = element.get("lon") or element.get("longitude")
        if lat is not None and lon is not None:
            coords.append((float(lat), float(lon)))
    elif elem_type == "way":
        geom_list = element.get("geometry")
        if isinstance(geom_list, list):
            for pt in geom_list:
                if isinstance(pt, dict) and "lat" in pt and "lon" in pt:
                    coords.append((float(pt["lat"]), float(pt["lon"])))
    elif elem_type == "relation":
        # Check relation members with geometry
        members = element.get("members", [])
        for m in members:
            if isinstance(m, dict) and "geometry" in m and isinstance(m["geometry"], list):
                for pt in m["geometry"]:
                    if isinstance(pt, dict) and "lat" in pt and "lon" in pt:
                        coords.append((float(pt["lat"]), float(pt["lon"])))

    return coords


def resolve_uncertain_candidate(
    osm_type: str,
    osm_id: Any,
    query_lat: float,
    query_lon: float,
    radius_km: float,
    bounds: Optional[Tuple[float, float, float, float]] = None,
    client: Optional[OverpassClient] = None,
    breaker: Optional[CircuitBreaker] = None,
    cache: Optional[GeometryProbeCache] = None,
) -> GeometryResolutionResult:
    """Execute an on-demand, single-element geometry probe to resolve spatial inclusion.

    Args:
        osm_type: OSM element type ('node', 'way', 'relation').
        osm_id: OSM element numeric identifier.
        query_lat: Search origin latitude.
        query_lon: Search origin longitude.
        radius_km: Search radius in kilometres.
        bounds: Optional (minlat, minlon, maxlat, maxlon) bounding box for complexity check.
        client: Optional OverpassClient instance (defaults to standard configured client).
        breaker: Optional NatureFastCircuitBreaker (defaults to GLOBAL_NATURE_FAST_ENGINE.breaker).
        cache: Optional GeometryProbeCache instance (defaults to GLOBAL_PROBE_CACHE).

    Returns:
        GeometryResolutionResult documenting the outcome and measured nearest geometry.
    """
    # 1. Validate inputs
    try:
        norm_type, num_id = validate_osm_target(osm_type, osm_id)
    except ValueError as exc:
        return GeometryResolutionResult(
            osm_type=str(osm_type),
            osm_id=0,
            outcome=GeometryResolutionOutcome.FAILED_INCONCLUSIVE,
            measured_min_distance_m=None,
            query_radius_m=radius_km * 1000.0,
            is_verified_inside=False,
            explanation=f"Validation error: {exc}",
            error=str(exc),
        )

    radius_m = radius_km * 1000.0

    # 2. Check cached evaluation
    cache_inst = cache or GLOBAL_PROBE_CACHE
    eval_cache_key = f"probe_eval:{norm_type}:{num_id}:{round(query_lat, 5)}:{round(query_lon, 5)}:{int(round(radius_m))}"
    cached_eval = cache_inst.get(eval_cache_key)
    if cached_eval is not None and isinstance(cached_eval, GeometryResolutionResult):
        # Return cached result with cache_hit flag True
        return GeometryResolutionResult(
            osm_type=cached_eval.osm_type,
            osm_id=cached_eval.osm_id,
            outcome=cached_eval.outcome,
            measured_min_distance_m=cached_eval.measured_min_distance_m,
            query_radius_m=cached_eval.query_radius_m,
            is_verified_inside=cached_eval.is_verified_inside,
            explanation=cached_eval.explanation,
            coordinates_count=cached_eval.coordinates_count,
            cache_hit=True,
            error=cached_eval.error,
        )

    # 3. Check circuit breaker state
    active_breaker = breaker or GLOBAL_NATURE_FAST_ENGINE.breaker
    if active_breaker.state == "OPEN":
        cooldown = getattr(active_breaker, "cooldown_seconds", 45.0)
        return GeometryResolutionResult(
            osm_type=norm_type,
            osm_id=num_id,
            outcome=GeometryResolutionOutcome.CIRCUIT_OPEN,
            measured_min_distance_m=None,
            query_radius_m=radius_m,
            is_verified_inside=False,
            explanation=(
                f"Overpass circuit breaker is OPEN (cooldown {cooldown:.0f}s). "
                f"Geometry probe skipped to protect public servers. Candidate remains uncertain."
            ),
        )

    # 4. Check relation complexity safeguards
    if norm_type == "relation":
        if bounds is not None and len(bounds) == 4:
            minlat, minlon, maxlat, maxlon = bounds
            diagonal_m = calculate_haversine_distance_m(minlat, minlon, maxlat, maxlon)
            if diagonal_m > MAX_SAFE_RELATION_DIAGONAL_KM * 1000.0:
                diag_km = round(diagonal_m / 1000.0, 1)
                return GeometryResolutionResult(
                    osm_type=norm_type,
                    osm_id=num_id,
                    outcome=GeometryResolutionOutcome.DECLINED_COMPLEXITY,
                    measured_min_distance_m=None,
                    query_radius_m=radius_m,
                    is_verified_inside=False,
                    explanation=(
                        f"Relation bounding box diagonal ({diag_km} km) exceeds safe limit of {MAX_SAFE_RELATION_DIAGONAL_KM:.1f} km. "
                        f"Full geometry download deferred to protect server memory. Candidate remains uncertain."
                    ),
                )

    # 5. Acquire single-probe concurrency lock
    # Never bypass rate limits or run concurrent background probes
    acquired = GLOBAL_PROBE_LOCK.acquire(blocking=False)
    if not acquired:
        return GeometryResolutionResult(
            osm_type=norm_type,
            osm_id=num_id,
            outcome=GeometryResolutionOutcome.FAILED_INCONCLUSIVE,
            measured_min_distance_m=None,
            query_radius_m=radius_m,
            is_verified_inside=False,
            explanation=(
                "Another geometry probe is currently in progress. "
                "Concurrent probes are restricted to protect upstream rate limits. Please try again shortly."
            ),
            error="Concurrent probe restricted",
        )

    try:
        # Check raw geometry cache
        geom_cache_key = f"raw_geom:{norm_type}:{num_id}"
        coords = cache_inst.get(geom_cache_key)

        if coords is None:
            # Build and execute single-element targeted query
            query = build_element_geometry_query(norm_type, num_id)
            active_client = client or OverpassClient(max_retries=0)

            try:
                payload = active_client.execute_query(
                    query=query,
                    timeout=PROBE_SOCKET_TIMEOUT_SEC,
                    max_retries=0,
                )
            except (OverpassTimeoutError, OverpassConnectionError, OverpassRateLimitError) as exc:
                active_breaker.record_failure()
                return GeometryResolutionResult(
                    osm_type=norm_type,
                    osm_id=num_id,
                    outcome=GeometryResolutionOutcome.FAILED_INCONCLUSIVE,
                    measured_min_distance_m=None,
                    query_radius_m=radius_m,
                    is_verified_inside=False,
                    explanation=(
                        f"Upstream Overpass request failed ({type(exc).__name__}: {exc}). "
                        f"Feature existence or inclusion remains uncertain; NOT assumed to be outside."
                    ),
                    error=str(exc),
                )
            except OverpassError as exc:
                active_breaker.record_failure()
                return GeometryResolutionResult(
                    osm_type=norm_type,
                    osm_id=num_id,
                    outcome=GeometryResolutionOutcome.FAILED_INCONCLUSIVE,
                    measured_min_distance_m=None,
                    query_radius_m=radius_m,
                    is_verified_inside=False,
                    explanation=(
                        f"Overpass error ({exc}). Candidate remains uncertain."
                    ),
                    error=str(exc),
                )
            except Exception as exc:
                active_breaker.record_failure()
                return GeometryResolutionResult(
                    osm_type=norm_type,
                    osm_id=num_id,
                    outcome=GeometryResolutionOutcome.FAILED_INCONCLUSIVE,
                    measured_min_distance_m=None,
                    query_radius_m=radius_m,
                    is_verified_inside=False,
                    explanation=f"Probe execution error: {exc}. Candidate remains uncertain.",
                    error=str(exc),
                )

            elements = payload.get("elements", []) if isinstance(payload, dict) else []
            if not elements:
                return GeometryResolutionResult(
                    osm_type=norm_type,
                    osm_id=num_id,
                    outcome=GeometryResolutionOutcome.FAILED_INCONCLUSIVE,
                    measured_min_distance_m=None,
                    query_radius_m=radius_m,
                    is_verified_inside=False,
                    explanation="No element matching this ID was returned by Overpass. Feature remains uncertain.",
                    error="Empty response from Overpass",
                )

            coords = extract_coordinates_from_element(elements[0])
            if not coords:
                return GeometryResolutionResult(
                    osm_type=norm_type,
                    osm_id=num_id,
                    outcome=GeometryResolutionOutcome.FAILED_INCONCLUSIVE,
                    measured_min_distance_m=None,
                    query_radius_m=radius_m,
                    is_verified_inside=False,
                    explanation="Element returned without coordinate geometry. Feature remains uncertain.",
                    error="Missing coordinate geometry in element",
                )

            # Cache the raw geometry
            cache_inst.put(geom_cache_key, coords)
            active_breaker.record_success()

        # 6. Compute exact minimum distance to query center
        min_dist_m = min(
            calculate_haversine_distance_m(query_lat, query_lon, c_lat, c_lon)
            for c_lat, c_lon in coords
        )

        min_dist_km = min_dist_m / 1000.0
        rad_km = radius_m / 1000.0

        if min_dist_m <= radius_m:
            outcome = GeometryResolutionOutcome.RESOLVED_INSIDE
            is_inside = True
            expl = (
                f"Geometry verified inside search radius! Nearest point is ~{min_dist_km:.2f} km "
                f"from your search center (within {rad_km:.2f} km radius)."
            )
        else:
            outcome = GeometryResolutionOutcome.RESOLVED_OUTSIDE
            is_inside = False
            expl = (
                f"Geometry verified outside search radius: Nearest coordinate is ~{min_dist_km:.2f} km, "
                f"which exceeds the {rad_km:.2f} km search radius. (Candidate was present in cache from a larger search)."
            )

        res = GeometryResolutionResult(
            osm_type=norm_type,
            osm_id=num_id,
            outcome=outcome,
            measured_min_distance_m=min_dist_m,
            query_radius_m=radius_m,
            is_verified_inside=is_inside,
            explanation=expl,
            coordinates_count=len(coords),
        )

        # Cache evaluation result
        cache_inst.put(eval_cache_key, res)
        return res

    finally:
        GLOBAL_PROBE_LOCK.release()
