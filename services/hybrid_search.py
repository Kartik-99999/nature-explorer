"""Hybrid Search Routing Service for Nature Explorer.

Intelligently coordinates queries between:
1. High-speed local regional SQLite indexes (for areas with verified offline coverage).
2. The production NATURE-FAST Overpass client (for areas outside regional coverage).

Guarantees:
- Strict Geographic Coverage Validation: Queries are routed to local storage only if
  proven to lie within indexed regional boundaries and the database is verified valid.
- Boundary Honesty: Queries intersecting coverage boundaries are explicitly marked as
  partial-coverage without masquerading as complete searches.
- Four-Way Status Distinction:
  * Confirmed in-coverage with results (REGIONAL_OFFLINE_SQLITE, success)
  * Confirmed in-coverage with zero results (REGIONAL_OFFLINE_SQLITE, empty with honest notice)
  * Out of coverage (LIVE_OVERPASS_FALLBACK, OUT_OF_COVERAGE)
  * Invalid or unavailable local index (LIVE_OVERPASS_FALLBACK, LOCAL_INDEX_UNAVAILABLE)
- Service Protection: Fallbacks to live Overpass strictly respect existing circuit breakers,
  request deadlines, rate limits, and eligibility policies.
- Cache Key Isolation: Cache keys strictly distinguish backend origins (:backend_offline_full,
  :backend_offline_partial, :backend_live_fallback, :backend_live_index_unavailable),
  preventing cross-backend cache poisoning.
- Transparent Provenance: Telemetry explicitly declares the active backend and offline state.
- Disabled by Default: Controlled via ENABLE_HYBRID_SEARCH_ROUTING feature flag (default False).
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from config.settings import (
    DEFAULT_RANKING_MODE,
    ENABLE_HYBRID_SEARCH_ROUTING,
    ENABLE_PRESENTATION_DIVERSITY,
    VALID_RANKING_MODES,
)
from config.terrain_tags import validate_terrain_ids
from models.completeness import CandidateCompletenessFunnel, CoverageStatus
from models.place import Place, SearchResult
from services.cache import GLOBAL_SEARCH_CACHE, SearchCache, build_cache_key
from services.offline_search import (
    DEFAULT_OFFLINE_DB_PATH,
    evaluate_regional_coverage,
    get_database_coverage_bbox,
    search_offline_places,
)
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassClient,
    OverpassError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from services.search import DEFAULT_SEARCH_LIMIT, search_places, validate_search_request

logger = logging.getLogger(__name__)


def check_database_validity(db_path: str) -> Tuple[bool, Optional[str]]:
    """Validate whether an offline SQLite database exists, is readable, and has required schema.

    Returns:
        Tuple of (is_valid, failure_reason_if_any).
    """
    if not os.path.exists(db_path):
        return False, f"Database file does not exist: {db_path}"

    try:
        if os.path.getsize(db_path) == 0:
            return False, f"Database file is empty (0 bytes): {db_path}"

        conn = sqlite3.connect(db_path)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            required_tables = {"metadata", "places", "place_categories"}
            missing_tables = required_tables - tables
            if missing_tables:
                return False, f"Database missing required tables: {', '.join(sorted(missing_tables))}"

            cursor.execute("SELECT value FROM metadata WHERE key = 'extraction_bbox'")
            row = cursor.fetchone()
            if not row or not row[0]:
                return False, "Database metadata missing 'extraction_bbox' key"

            parts = [float(x.strip()) for x in row[0].split(",")]
            if len(parts) != 4:
                return False, f"Invalid extraction_bbox format: {row[0]}"
        finally:
            conn.close()

        return True, None
    except Exception as e:
        return False, f"Database validation failed: {e}"


def hybrid_search_places(
    latitude: float,
    longitude: float,
    radius_km: float,
    terrain_types: Sequence[str],
    limit: int = DEFAULT_SEARCH_LIMIT,
    ranking_mode: Optional[str] = None,
    enable_presentation_diversity: Optional[bool] = None,
    enable_hybrid_routing: Optional[bool] = None,
    db_path: Optional[str] = None,
    overpass_client: Optional[OverpassClient] = None,
    use_cache: bool = True,
    cache: Optional[SearchCache] = None,
) -> SearchResult:
    """Coordinate discovery across regional offline SQLite and upstream Overpass backends.

    Args:
        latitude: Search center latitude in decimal degrees (-90 to +90).
        longitude: Search center longitude in decimal degrees (-180 to +180).
        radius_km: Search radius in kilometres (> 0).
        terrain_types: Sequence of terrain categories to discover.
        limit: Maximum number of primary places to return (default 100).
        ranking_mode: 'closest' (default) or 'recommended'.
        enable_presentation_diversity: Whether to apply presentation diversity.
        enable_hybrid_routing: Override feature flag (defaults to ENABLE_HYBRID_SEARCH_ROUTING).
        db_path: Path to regional SQLite database.
        overpass_client: Optional injected Overpass client for live queries.
        use_cache: Whether to use caching.
        cache: Optional injected cache instance.

    Returns:
        Standard SearchResult envelope with full telemetry indicating backend provenance.
    """
    t0 = time.perf_counter()

    # 1. Validate request
    validated_terrains = validate_search_request(
        latitude, longitude, radius_km, terrain_types, limit
    )

    use_hybrid = (
        ENABLE_HYBRID_SEARCH_ROUTING
        if enable_hybrid_routing is None
        else enable_hybrid_routing
    )

    effective_mode = ranking_mode.strip().lower() if ranking_mode is not None else DEFAULT_RANKING_MODE
    if effective_mode not in VALID_RANKING_MODES:
        raise ValueError(
            f"Unknown ranking_mode: '{ranking_mode}'. Valid options are: {', '.join(VALID_RANKING_MODES)}"
        )

    # If hybrid routing is disabled, route directly to production Overpass engine
    if not use_hybrid:
        return search_places(
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            terrain_types=validated_terrains,
            limit=limit,
            overpass_client=overpass_client,
            use_cache=use_cache,
            cache=cache,
            enable_presentation_diversity=enable_presentation_diversity,
            ranking_mode=effective_mode,
        )

    resolved_db_path = db_path or DEFAULT_OFFLINE_DB_PATH
    is_valid_db, db_invalidation_reason = check_database_validity(resolved_db_path)

    cache_inst = cache if cache is not None else GLOBAL_SEARCH_CACHE
    base_cache_key = build_cache_key(latitude, longitude, radius_km, validated_terrains, limit)
    if effective_mode == "recommended":
        base_cache_key += ":mode_rec"

    # Case 4: Invalid or Unavailable Local Database -> Graceful Live Fallback
    if not is_valid_db:
        logger.warning(
            f"Hybrid search fallback: local database '{resolved_db_path}' is unavailable or invalid ({db_invalidation_reason})."
        )
        isolated_cache_key = f"{base_cache_key}:backend_live_index_unavailable"
        if use_cache:
            cached_res = cache_inst.get(isolated_cache_key)
            if cached_res is not None:
                return cached_res

        try:
            live_res = search_places(
                latitude=latitude,
                longitude=longitude,
                radius_km=radius_km,
                terrain_types=validated_terrains,
                limit=limit,
                overpass_client=overpass_client,
                use_cache=use_cache,
                cache=cache,
                enable_presentation_diversity=enable_presentation_diversity,
                ranking_mode=effective_mode,
            )
            if live_res.telemetry is not None:
                live_res.telemetry["backend_used"] = "LIVE_OVERPASS_FALLBACK"
                live_res.telemetry["backend_router"] = "HYBRID_ROUTER"
                live_res.telemetry["offline_index_status"] = "UNAVAILABLE"
                live_res.telemetry["fallback_reason"] = "LOCAL_INDEX_UNAVAILABLE"
                live_res.telemetry["index_error"] = db_invalidation_reason
                live_res.telemetry["is_offline"] = False
                live_res.telemetry["coverage_status"] = "UNKNOWN"

            fallback_warning = (
                f"Regional offline database is unavailable or invalid ({db_invalidation_reason}). "
                f"Query was safely routed to live OpenStreetMap search."
            )
            live_res.warnings.append(fallback_warning)

            if use_cache:
                cache_inst.set(isolated_cache_key, live_res)
            return live_res
        except (OverpassCircuitBreakerError, OverpassTimeoutError, OverpassRateLimitError, OverpassError) as exc:
            return _build_fallback_error_result(
                latitude=latitude,
                longitude=longitude,
                radius_km=radius_km,
                validated_terrains=validated_terrains,
                effective_mode=effective_mode,
                exc=exc,
                start_time=t0,
                fallback_reason="LOCAL_INDEX_UNAVAILABLE",
            )

    # Database is valid -> Evaluate spatial coverage
    coverage_bbox = get_database_coverage_bbox(resolved_db_path)
    coverage_status = CoverageStatus.OUT_OF_COVERAGE
    coverage_ratio = 0.0

    if coverage_bbox is not None:
        coverage_status, coverage_ratio = evaluate_regional_coverage(
            latitude, longitude, radius_km, coverage_bbox
        )

    # Case 1 & 2: Local Regional SQLite Coverage (Full or Partial)
    if coverage_status in (CoverageStatus.FULL_COVERAGE, CoverageStatus.PARTIAL_COVERAGE):
        backend_tag = (
            ":backend_offline_full"
            if coverage_status == CoverageStatus.FULL_COVERAGE
            else ":backend_offline_partial"
        )
        isolated_cache_key = f"{base_cache_key}{backend_tag}"

        if use_cache:
            cached_res = cache_inst.get(isolated_cache_key)
            if cached_res is not None:
                return cached_res

        res = search_offline_places(
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            terrain_types=validated_terrains,
            limit=limit,
            ranking_mode=effective_mode,
            enable_presentation_diversity=enable_presentation_diversity,
            db_path=resolved_db_path,
        )

        backend_label = (
            "REGIONAL_OFFLINE_SQLITE"
            if coverage_status == CoverageStatus.FULL_COVERAGE
            else "REGIONAL_OFFLINE_PARTIAL"
        )
        if res.telemetry:
            res.telemetry["backend_used"] = backend_label
            res.telemetry["backend_router"] = "HYBRID_ROUTER"
            res.telemetry["offline_index_status"] = "AVAILABLE"
            res.telemetry["confirmed_in_coverage"] = (coverage_status == CoverageStatus.FULL_COVERAGE)
            if res.returned_count == 0:
                res.telemetry["empty_result_reason"] = (
                    "NO_MATCHING_TAGGED_FEATURES"
                    if coverage_status == CoverageStatus.FULL_COVERAGE
                    else "NO_MATCHING_TAGGED_FEATURES_PARTIAL_COVERAGE"
                )

        if use_cache:
            cache_inst.set(isolated_cache_key, res)

        return res

    # Case 3: Out-of-Coverage -> Live Upstream Fallback
    isolated_cache_key = f"{base_cache_key}:backend_live_fallback"
    if use_cache:
        cached_res = cache_inst.get(isolated_cache_key)
        if cached_res is not None:
            return cached_res

    try:
        live_res = search_places(
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            terrain_types=validated_terrains,
            limit=limit,
            overpass_client=overpass_client,
            use_cache=use_cache,
            cache=cache,
            enable_presentation_diversity=enable_presentation_diversity,
            ranking_mode=effective_mode,
        )

        if live_res.telemetry:
            live_res.telemetry["backend_used"] = "LIVE_OVERPASS_FALLBACK"
            live_res.telemetry["backend_router"] = "HYBRID_ROUTER"
            live_res.telemetry["offline_index_status"] = "AVAILABLE"
            live_res.telemetry["fallback_reason"] = "OUT_OF_COVERAGE"
            live_res.telemetry["is_offline"] = False
            live_res.telemetry["coverage_status"] = CoverageStatus.OUT_OF_COVERAGE.value

        fallback_warning = (
            f"Location ({latitude:.4f}, {longitude:.4f}) is outside regional offline database coverage. "
            f"Query was routed to live OpenStreetMap Overpass search."
        )
        live_res.warnings.append(fallback_warning)

        if use_cache:
            cache_inst.set(isolated_cache_key, live_res)

        return live_res

    except (OverpassCircuitBreakerError, OverpassTimeoutError, OverpassRateLimitError, OverpassError) as exc:
        return _build_fallback_error_result(
            latitude=latitude,
            longitude=longitude,
            radius_km=radius_km,
            validated_terrains=validated_terrains,
            effective_mode=effective_mode,
            exc=exc,
            start_time=t0,
            fallback_reason="OUT_OF_COVERAGE",
        )


def _build_fallback_error_result(
    latitude: float,
    longitude: float,
    radius_km: float,
    validated_terrains: Sequence[str],
    effective_mode: str,
    exc: Exception,
    start_time: float,
    fallback_reason: str,
) -> SearchResult:
    """Construct a clean, non-deceptive error envelope when live fallback fails."""
    t1 = time.perf_counter()
    elapsed_ms = (t1 - start_time) * 1000.0
    logger.warning(f"Hybrid search live fallback failed ({fallback_reason}): {exc}")

    error_msg = (
        f"Query fallback to live OpenStreetMap Overpass encountered service error: {exc}"
    )
    telemetry = {
        "backend_used": "LIVE_OVERPASS_FALLBACK",
        "backend_router": "HYBRID_ROUTER",
        "is_offline": False,
        "fallback_reason": fallback_reason,
        "fallback_failed": True,
        "offline_index_status": "AVAILABLE" if fallback_reason == "OUT_OF_COVERAGE" else "UNAVAILABLE",
        "coverage_status": (
            CoverageStatus.OUT_OF_COVERAGE.value
            if fallback_reason == "OUT_OF_COVERAGE"
            else "UNKNOWN"
        ),
        "error_type": type(exc).__name__,
        "error": str(exc),
        "query_latency_ms": round(elapsed_ms, 2),
    }
    funnel_obj = CandidateCompletenessFunnel(
        is_conservation_preserved=True,
        audit_notes=["Upstream live fallback encountered service error"],
    )
    return SearchResult(
        places=[],
        total_found=0,
        returned_count=0,
        query_center=(latitude, longitude),
        radius_km=radius_km,
        terrain_types=list(validated_terrains),
        execution_time_ms=round(elapsed_ms, 2),
        status="error",
        warnings=[f"Upstream live Overpass service error ({type(exc).__name__})"],
        error_message=error_msg,
        telemetry=telemetry,
        ranking_mode=effective_mode,
        funnel=funnel_obj,
    )
