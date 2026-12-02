"""Starlette ASGI backend application for Nature Explorer (non-Streamlit web platform).

Provides typed JSON endpoints delegating exclusively to the headless discovery services:
- GET  /api/health           -> Runtime health, circuit breaker state, local DB status
- GET  /api/config           -> Location presets, terrain categories, default feature flags
- GET  /api/coverage         -> Regional SQLite coverage bbox, validity check, manifest metadata
- POST /api/search           -> Geocoding + Search/Hybrid dispatch + Evidence/Topography enrichment
- POST /api/geometry/resolve -> Safe single-element on-demand geometry boundary probe

Serves the bundled standalone cartographic frontend from web/static/ without Streamlit.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from config.settings import (
    DEFAULT_RANKING_MODE,
    ENABLE_HYBRID_SEARCH_ROUTING,
    ENABLE_PRESENTATION_DIVERSITY,
    ENABLE_RELEVANCE_RANKING,
    ENABLE_TOPOGRAPHIC_ELEVATION_BADGES,
)
from models.completeness import CoverageStatus
from services.cache import SearchCache
from services.geocoding import GeocodingError, resolve_location
from services.geometry_resolver import resolve_uncertain_candidate, validate_osm_target
from services.hybrid_search import check_database_validity, hybrid_search_places
from services.nature_fast_adapter import GLOBAL_NATURE_FAST_ENGINE
from services.offline_search import (
    DEFAULT_OFFLINE_DB_PATH,
    evaluate_regional_coverage,
    get_database_coverage_bbox,
)
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassClient,
    OverpassConnectionError,
    OverpassError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from services.search import DEFAULT_SEARCH_LIMIT, search_places
from web.serializers import (
    NORTH_INDIA_PRESETS,
    load_manifest_summary,
    serialize_feature_flags,
    serialize_search_response,
    serialize_terrain_definitions,
)

logger = logging.getLogger(__name__)

DEFAULT_STATIC_DIR = Path(__file__).resolve().parent / "static"


def _error_response(
    status_code: int,
    code: str,
    message: str,
    details: Optional[Dict[str, Any]] = None,
) -> JSONResponse:
    """Consistent structured API error envelope."""
    payload: Dict[str, Any] = {
        "error": {
            "code": code,
            "message": message,
        }
    }
    if details:
        payload["error"]["details"] = details
    return JSONResponse(payload, status_code=status_code)


def _format_bbox(bbox: Optional[tuple]) -> Optional[Dict[str, float]]:
    if bbox is None:
        return None
    return {
        "min_lon": bbox[0],
        "min_lat": bbox[1],
        "max_lon": bbox[2],
        "max_lat": bbox[3],
    }


def create_app(
    overpass_client: Optional[OverpassClient] = None,
    cache: Optional[SearchCache] = None,
    db_path: Optional[str] = None,
    resolve_location_fn: Optional[Callable[[str], tuple]] = None,
    static_dir: Optional[Path] = None,
) -> Starlette:
    """Create configured Starlette ASGI app with injectable dependencies for deterministic tests."""
    resolved_db_path = db_path or DEFAULT_OFFLINE_DB_PATH
    geocoder = resolve_location_fn or resolve_location
    assets_root = Path(static_dir) if static_dir is not None else DEFAULT_STATIC_DIR

    async def api_health(request: Request) -> JSONResponse:
        db_valid, db_error = check_database_validity(resolved_db_path)
        bbox = get_database_coverage_bbox(resolved_db_path) if db_valid else None
        cb_label = str(getattr(GLOBAL_NATURE_FAST_ENGINE.breaker, "state", "CLOSED"))
        return JSONResponse(
            {
                "status": "ok",
                "service": "nature-explorer-web",
                "rc_baseline": "0.2.0-rc1",
                "ui_runtime": "standalone-web-atlas",
                "streamlit_required": False,
                "circuit_breaker_state": cb_label,
                "offline_index": {
                    "available": db_valid,
                    "path": resolved_db_path,
                    "error": db_error,
                    "coverage_bbox": _format_bbox(bbox),
                },
                "feature_flags": serialize_feature_flags(),
            }
        )

    async def api_coverage(request: Request) -> JSONResponse:
        db_valid, db_error = check_database_validity(resolved_db_path)
        bbox = get_database_coverage_bbox(resolved_db_path) if db_valid else None
        manifest = load_manifest_summary()
        return JSONResponse(
            {
                "available": db_valid,
                "database_path": resolved_db_path,
                "error": db_error,
                "coverage_bbox": _format_bbox(bbox),
                "manifest": manifest,
            }
        )

    async def api_config(request: Request) -> JSONResponse:
        db_valid, db_error = check_database_validity(resolved_db_path)
        bbox = get_database_coverage_bbox(resolved_db_path) if db_valid else None
        return JSONResponse(
            {
                "presets": NORTH_INDIA_PRESETS,
                "terrains": serialize_terrain_definitions(),
                "default_terrains": ["lakes", "rivers", "forests", "hills_peaks"],
                "defaults": serialize_feature_flags(),
                "offline_coverage": {
                    "available": db_valid,
                    "error": db_error,
                    "coverage_bbox": _format_bbox(bbox),
                    "manifest": load_manifest_summary(),
                },
            }
        )

    async def api_search(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _error_response(400, "INVALID_JSON", "Request body must be valid JSON.")

        if not isinstance(body, dict):
            return _error_response(400, "INVALID_PAYLOAD", "JSON body must be an object.")

        location_str = body.get("location")
        raw_lat = body.get("latitude")
        raw_lon = body.get("longitude")
        radius_km = body.get("radius_km") if body.get("radius_km") is not None else 10.0
        terrain_types = body.get("terrain_types")
        if terrain_types is None:
            terrain_types = ["lakes", "rivers", "forests", "hills_peaks"]
        limit = body.get("limit") if body.get("limit") is not None else DEFAULT_SEARCH_LIMIT
        ranking_mode = (
            body.get("ranking_mode")
            if body.get("ranking_mode") is not None
            else DEFAULT_RANKING_MODE
        )
        enable_diversity = (
            body.get("enable_presentation_diversity")
            if body.get("enable_presentation_diversity") is not None
            else ENABLE_PRESENTATION_DIVERSITY
        )
        enable_hybrid = (
            body.get("enable_hybrid_routing")
            if body.get("enable_hybrid_routing") is not None
            else ENABLE_HYBRID_SEARCH_ROUTING
        )
        enable_topo = (
            body.get("enable_topographic_badges")
            if body.get("enable_topographic_badges") is not None
            else ENABLE_TOPOGRAPHIC_ELEVATION_BADGES
        )
        use_cache = bool(body.get("use_cache", True))

        if not isinstance(enable_hybrid, bool) or not isinstance(enable_topo, bool) or not isinstance(enable_diversity, bool):
            return _error_response(
                422,
                "INVALID_FLAG_TYPE",
                "Boolean feature flags must be explicit JSON booleans.",
            )

        # Resolve coordinates from explicit lat/lon or location string
        if raw_lat is not None and raw_lon is not None:
            try:
                lat = float(raw_lat)
                lon = float(raw_lon)
            except (TypeError, ValueError):
                return _error_response(422, "INVALID_COORDINATES", "latitude and longitude must be numeric.")
            resolved_label = str(location_str).strip() if location_str else f"Coordinates ({lat:.4f}, {lon:.4f})"
        elif location_str and isinstance(location_str, str) and location_str.strip():
            try:
                lat, lon, resolved_label = await run_in_threadpool(geocoder, location_str.strip())
            except GeocodingError as ge:
                return _error_response(400, "GEOCODING_ERROR", str(ge))
            except Exception as ex:
                return _error_response(502, "GEOCODING_UPSTREAM_ERROR", f"Unable to resolve location: {ex}")
        else:
            return _error_response(
                422,
                "MISSING_LOCATION",
                "Provide either a location string or explicit latitude/longitude coordinates.",
            )

        try:
            radius_val = float(radius_km)
            limit_val = int(limit)
        except (TypeError, ValueError):
            return _error_response(422, "INVALID_PARAMETERS", "radius_km must be numeric and limit must be an integer.")

        def _execute_discovery():
            if enable_hybrid:
                return hybrid_search_places(
                    latitude=lat,
                    longitude=lon,
                    radius_km=radius_val,
                    terrain_types=terrain_types,
                    limit=limit_val,
                    ranking_mode=ranking_mode,
                    enable_presentation_diversity=enable_diversity,
                    enable_hybrid_routing=True,
                    db_path=resolved_db_path,
                    overpass_client=overpass_client,
                    use_cache=use_cache,
                    cache=cache,
                )
            return search_places(
                latitude=lat,
                longitude=lon,
                radius_km=radius_val,
                terrain_types=terrain_types,
                limit=limit_val,
                overpass_client=overpass_client,
                use_cache=use_cache,
                cache=cache,
                enable_presentation_diversity=enable_diversity,
                enable_relevance_ranking=(
                    ranking_mode == "recommended"
                    if ranking_mode is not None
                    else ENABLE_RELEVANCE_RANKING
                ),
                ranking_mode=ranking_mode,
            )

        def _upstream_failure_details(
            detail: str,
            fallback_reason: Optional[str] = None,
        ) -> Dict[str, Any]:
            db_ok, _ = check_database_validity(resolved_db_path)
            cov_bbox = get_database_coverage_bbox(resolved_db_path) if db_ok else None
            cov_status_val: Optional[str] = None
            within_offline = False
            if db_ok and cov_bbox is not None:
                try:
                    cov_status, _ratio = evaluate_regional_coverage(lat, lon, radius_val, cov_bbox)
                    cov_status_val = cov_status.value
                    within_offline = cov_status != CoverageStatus.OUT_OF_COVERAGE
                except Exception:
                    cov_status_val = None
                    within_offline = False
            details: Dict[str, Any] = {
                "detail": detail,
                "offline_index_available": db_ok,
                "within_offline_coverage": within_offline,
                "coverage_status": cov_status_val,
                "hybrid_routing": enable_hybrid,
            }
            if fallback_reason is not None:
                details["fallback_reason"] = fallback_reason
            return details

        def _upstream_error_response(
            exc_name: str,
            detail: str,
            fallback_reason: Optional[str] = None,
        ) -> JSONResponse:
            detail_low = detail.lower()
            if (
                exc_name == "OverpassCircuitBreakerError"
                or "circuit breaker" in detail_low
                or "circuit is open" in detail_low
            ):
                http_status, code = 503, "CIRCUIT_BREAKER_OPEN"
                msg = (
                    "Coordinates lie outside the local Kalka–Morni–Chandigarh SQLite extract and require Live Overpass, "
                    "whose circuit breaker is temporarily OPEN to protect public servers."
                    if fallback_reason == "OUT_OF_COVERAGE"
                    else "Upstream OpenStreetMap Overpass circuit breaker is temporarily OPEN to protect public servers."
                )
            elif exc_name == "OverpassRateLimitError" or "429" in detail_low or "rate limit" in detail_low:
                http_status, code = 429, "OVERPASS_RATE_LIMIT"
                msg = "Upstream Overpass server rate limit reached. Wait briefly or enable Regional Offline Acceleration if inside North India pilot bounds."
            elif exc_name == "OverpassTimeoutError" or "timeout" in detail_low or "timed out" in detail_low or "504" in detail_low:
                http_status, code = 504, "OVERPASS_TIMEOUT"
                msg = "Upstream Overpass query timed out. Reduce radius or select fewer terrain categories."
            else:
                http_status, code = 502, "OVERPASS_UPSTREAM_ERROR"
                msg = detail
            logger.warning("Upstream search error [%s HTTP %s]: %s", code, http_status, detail)
            return _error_response(
                http_status,
                code,
                msg,
                _upstream_failure_details(detail, fallback_reason=fallback_reason),
            )

        try:
            result = await run_in_threadpool(_execute_discovery)
        except (ValueError, TypeError) as ve:
            return _error_response(422, "VALIDATION_ERROR", str(ve))
        except OverpassQueryError as qe:
            return _error_response(400, "OVERPASS_QUERY_ERROR", str(qe))
        except (OverpassCircuitBreakerError, OverpassRateLimitError, OverpassTimeoutError, OverpassConnectionError, OverpassError) as exc:
            return _upstream_error_response(type(exc).__name__, str(exc))

        if result.status == "error":
            tel = result.telemetry or {}
            err_detail = str(tel.get("error") or result.error_message or "Live Overpass fallback failed")
            return _upstream_error_response(
                str(tel.get("error_type", "")),
                err_detail,
                fallback_reason=tel.get("fallback_reason"),
            )

        db_valid, _ = check_database_validity(resolved_db_path)
        cov_bbox = get_database_coverage_bbox(resolved_db_path) if db_valid else None
        payload = await run_in_threadpool(
            serialize_search_response,
            result,
            resolved_label,
            enable_hybrid,
            enable_topo,
            cov_bbox,
        )
        return JSONResponse(payload)

    async def api_geometry_resolve(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _error_response(400, "INVALID_JSON", "Request body must be valid JSON.")

        if not isinstance(body, dict):
            return _error_response(400, "INVALID_PAYLOAD", "JSON body must be an object.")

        try:
            osm_type = str(body.get("osm_type", ""))
            osm_id = body.get("osm_id")
            norm_type, norm_id = validate_osm_target(osm_type, osm_id)
            query_lat = float(body["query_lat"])
            query_lon = float(body["query_lon"])
            radius_km = float(body["radius_km"])
            raw_bounds = body.get("bounds")
            bounds = (
                (float(raw_bounds[0]), float(raw_bounds[1]), float(raw_bounds[2]), float(raw_bounds[3]))
                if isinstance(raw_bounds, (list, tuple)) and len(raw_bounds) == 4
                else None
            )
        except ValueError as ve:
            if "osm_type" in str(ve) or "osm_id" in str(ve) or "Unsupported osm_type" in str(ve):
                return _error_response(422, "INVALID_OSM_TARGET", str(ve))
            return _error_response(422, "INVALID_GEOMETRY_REQUEST", f"Invalid geometry probe parameters: {ve}")
        except (KeyError, TypeError) as exc:
            return _error_response(422, "INVALID_GEOMETRY_REQUEST", f"Invalid geometry probe parameters: {exc}")

        try:
            res = await run_in_threadpool(
                resolve_uncertain_candidate,
                osm_type=norm_type,
                osm_id=norm_id,
                query_lat=query_lat,
                query_lon=query_lon,
                radius_km=radius_km,
                bounds=bounds,
                client=overpass_client,
            )
            return JSONResponse(res.to_dict())
        except ValueError as ve:
            return _error_response(422, "INVALID_OSM_TARGET", str(ve))

    async def serve_static_or_index(request: Request):
        rel = request.path_params.get("path", "").lstrip("/")
        resolved_root = assets_root.resolve()
        if rel:
            candidate = (assets_root / rel).resolve()
            # Strict path traversal protection immune to sibling-prefix directories
            if candidate.is_relative_to(resolved_root) and candidate.is_file():
                if rel.startswith("assets/"):
                    return FileResponse(
                        candidate,
                        headers={"Cache-Control": "public, max-age=31536000, immutable"},
                    )
                return FileResponse(candidate)
            return _error_response(404, "ASSET_NOT_FOUND", f"Static asset not found: /{rel}")
        index_file = resolved_root / "index.html"
        if not index_file.exists():
            return _error_response(
                503,
                "FRONTEND_NOT_BUILT",
                "Frontend bundle not found in web/static/. Run `cd frontend && npm run build` first.",
            )
        return FileResponse(index_file, headers={"Cache-Control": "no-cache"})

    routes = [
        Route("/api/health", api_health, methods=["GET"]),
        Route("/api/config", api_config, methods=["GET"]),
        Route("/api/coverage", api_coverage, methods=["GET"]),
        Route("/api/search", api_search, methods=["POST"]),
        Route("/api/geometry/resolve", api_geometry_resolve, methods=["POST"]),
        Route("/", serve_static_or_index, methods=["GET"]),
        Route("/{path:path}", serve_static_or_index, methods=["GET"]),
    ]

    return Starlette(debug=False, routes=routes)


app = create_app()


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    host = os.getenv("HOST", "127.0.0.1")
    uvicorn.run("web.api:app", host=host, port=port, reload=False)
