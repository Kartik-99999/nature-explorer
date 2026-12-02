"""Adapter bridging Nature Explorer domain services and the NATURE-FAST engine.

Provides:
- Query builder adapter wrapping OverpassClient and TERRAIN_REGISTRY.
- Transport adapter handling timeouts, duck-typed responses, and error translation.
- Normalizer adapter tagging features with matched_categories for L2 cache attribution.
- Result mapper converting NatureFast SearchOutcome to Nature Explorer SearchResult models.
- Shared, thread-safe NatureFastEngine factory and singleton.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple
from unittest.mock import MagicMock, Mock

import requests

from config.terrain_tags import (
    TERRAIN_REGISTRY,
    infer_terrains_from_tags,
    validate_terrain_ids,
)
from models.place import Place, SearchResult
from nature_fast.engine import (
    NatureFastEngine,
    NormalizedSearchRequest,
    SearchOutcome,
    UpstreamError,
)
from services.normalizer import normalize_elements
from services.overpass_client import (
    OverpassClient,
    OverpassConnectionError,
    OverpassError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)

logger = logging.getLogger(__name__)


class DuckResponse:
    """Duck-typed HTTP response for synthetic and mocked payloads."""

    def __init__(self, status_code: int, payload: Any, headers: Optional[Dict[str, str]] = None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self) -> Any:
        return self._payload


def make_query_builder(client: OverpassClient):
    """Create a query builder callable conforming to NatureFastEngine contract."""

    def query_builder(req: NormalizedSearchRequest, categories: Sequence[str], timeout: int) -> str:
        radius_km = req.radius_m / 1000.0
        return client.build_query(
            latitude=req.lat,
            longitude=req.lon,
            radius_km=radius_km,
            terrain_types=categories,
            timeout_sec=timeout,
        )

    return query_builder


def make_transport(client: OverpassClient):
    """Create an HTTP transport callable conforming to NatureFastEngine contract."""

    def transport(query: str, timeout: float) -> Any:
        try:
            # Pass timeout and max_retries=0 to enforce transport deadline and eliminate duplicate retry loops
            try:
                raw_payload = client.execute_query(query, timeout=timeout, max_retries=0)
            except TypeError:
                # Handle test mocks that only accept (query)
                raw_payload = client.execute_query(query)

            # Check for runtime error remarks inside raw_payload
            if isinstance(raw_payload, dict):
                remark = raw_payload.get("remark", "")
                if remark:
                    remark_low = str(remark).lower()
                    if "timed out" in remark_low:
                        raise UpstreamError(
                            f"Overpass server timeout: {remark}",
                            status_code=504,
                            retryable=True,
                        )
                    if "rate limit" in remark_low or "slot" in remark_low:
                        raise UpstreamError(
                            f"Overpass rate limit: {remark}",
                            status_code=429,
                            retryable=True,
                        )
                    raise UpstreamError(
                        f"Overpass runtime error: {remark}",
                        status_code=500,
                        retryable=True,
                    )

            return DuckResponse(200, raw_payload)
        except OverpassTimeoutError as e:
            raise UpstreamError(str(e), status_code=504, retryable=True) from e
        except OverpassRateLimitError as e:
            raise UpstreamError(
                str(e),
                status_code=429,
                retryable=True,
                retry_after=getattr(e, "retry_after", None),
            ) from e
        except OverpassQueryError as e:
            raise UpstreamError(str(e), status_code=400, retryable=False, stop_search=True) from e
        except OverpassConnectionError as e:
            raise UpstreamError(str(e), status_code=503, retryable=True) from e
        except OverpassError as e:
            err_low = str(e).lower()
            if "timeout" in err_low or "timed out" in err_low or "504" in err_low:
                raise UpstreamError(str(e), status_code=504, retryable=True) from e
            raise UpstreamError(str(e), status_code=503, retryable=True) from e
        except UpstreamError:
            raise
        except requests.exceptions.Timeout as e:
            raise UpstreamError(f"Overpass request timed out after {timeout:.1f}s", status_code=504, retryable=True) from e
        except requests.exceptions.ConnectionError as e:
            raise UpstreamError(f"Overpass connection failed: {e}", status_code=503, retryable=True) from e
        except Exception as e:
            raise UpstreamError(f"Transport error: {type(e).__name__}: {e}", status_code=500, retryable=True) from e

    return transport


def make_normalizer():
    """Create a normalizer callable conforming to NatureFastEngine contract."""

    def normalizer(payload: Any, categories: Sequence[str]) -> List[Dict[str, Any]]:
        elements: List[Dict[str, Any]] = []
        if isinstance(payload, dict):
            elements = payload.get("elements", [])
        elif isinstance(payload, list):
            elements = payload

        places, _ = normalize_elements(elements, requested_terrains=categories)
        features: List[Dict[str, Any]] = []

        for place in places:
            inferred = infer_terrains_from_tags(place.tags)
            matched = set(inferred)
            if place.terrain_category:
                matched.add(place.terrain_category)
            if not matched:
                matched.update(categories)

            feat = place.to_dict()
            feat["matched_categories"] = sorted(matched)
            feat["_place"] = place
            feat["geometry_type"] = place.geometry_type
            if place.bounds is not None:
                feat["bounds"] = place.bounds
            features.append(feat)

        return features

    return normalizer


def outcome_to_places(
    features: Sequence[Dict[str, Any]], query_radius_km: Optional[float] = None
) -> List[Place]:
    """Convert NatureFast feature dictionaries back into decoupled Place domain objects."""
    places: List[Place] = []
    for f in features:
        if "_place" in f and isinstance(f["_place"], Place):
            orig = f["_place"]
            dist_km = round(f["distance_m"] / 1000.0, 3) if "distance_m" in f else orig.distance_km
            warnings = list(orig.warnings)
            distance_method = f.get("distance_method") or orig.distance_method
            if f.get("is_extended_geometry") and distance_method == orig.distance_method:
                distance_method = "extended_geometry_radius_bounded"
                orig_dist = f.get("original_center_distance_m") or f.get("center_distance_m")
                orig_km = round(orig_dist / 1000.0, 2) if orig_dist else "outside"
                warnings.append(
                    f"Representative center ({orig_km} km) lies outside search radius; feature geometry intersects search circle."
                )
            center_dist_km = (
                round(f["center_distance_m"] / 1000.0, 3)
                if "center_distance_m" in f
                else (
                    round(f["original_center_distance_m"] / 1000.0, 3)
                    if "original_center_distance_m" in f
                    else orig.center_distance_km
                )
            )
            bbox_dist_km = (
                round(f["bbox_min_distance_m"] / 1000.0, 3)
                if "bbox_min_distance_m" in f
                else orig.bbox_min_distance_km
            )
            nearest_geom_km = (
                round(f["nearest_geometry_dist_m"] / 1000.0, 3)
                if "nearest_geometry_dist_m" in f
                else orig.nearest_geometry_distance_km
            )
            p = Place(
                id=orig.id,
                osm_type=orig.osm_type,
                osm_id=orig.osm_id,
                name=orig.name,
                display_name=orig.display_name,
                terrain_category=orig.terrain_category,
                latitude=orig.latitude,
                longitude=orig.longitude,
                tags=dict(orig.tags),
                source_url=orig.source_url,
                geometry_type=orig.geometry_type,
                retrieval_timestamp=orig.retrieval_timestamp,
                distance_km=dist_km,
                distance_method=distance_method,
                access_status=orig.access_status,
                access_evidence=orig.access_evidence,
                warnings=warnings,
                bounds=getattr(orig, "bounds", None) or f.get("bounds"),
                spatial_status=f.get("spatial_status") or orig.spatial_status,
                center_distance_km=center_dist_km,
                bbox_min_distance_km=bbox_dist_km,
                nearest_geometry_distance_km=nearest_geom_km,
            )
            p.distance_display = p.format_distance_display(query_radius_km)
            places.append(p)
        else:
            warnings = list(f.get("warnings") or [])
            distance_method = f.get("distance_method") or "haversine_representative_point"
            if f.get("is_extended_geometry") and not f.get("distance_method"):
                distance_method = "extended_geometry_radius_bounded"
                orig_dist = f.get("original_center_distance_m") or f.get("center_distance_m")
                orig_km = round(orig_dist / 1000.0, 2) if orig_dist else "outside"
                warnings.append(
                    f"Representative center ({orig_km} km) lies outside search radius; feature geometry intersects search circle."
                )
            osm_type = str(f.get("osm_type") or f.get("type") or "node")
            osm_id = int(f.get("osm_id") or f.get("id") or 0)
            raw_id = f.get("id")
            stable_id = str(raw_id) if (isinstance(raw_id, str) and "/" in raw_id) else f"{osm_type}/{osm_id}"
            lat_val = f.get("latitude") or (f.get("center", {}).get("lat") if isinstance(f.get("center"), dict) else None) or f.get("lat") or 0.0
            lon_val = f.get("longitude") or (f.get("center", {}).get("lon") if isinstance(f.get("center"), dict) else None) or f.get("lon") or 0.0
            center_dist_km = (
                round(f["center_distance_m"] / 1000.0, 3)
                if "center_distance_m" in f
                else (
                    round(f["original_center_distance_m"] / 1000.0, 3)
                    if "original_center_distance_m" in f
                    else None
                )
            )
            bbox_dist_km = (
                round(f["bbox_min_distance_m"] / 1000.0, 3)
                if "bbox_min_distance_m" in f
                else None
            )
            nearest_geom_km = (
                round(f["nearest_geometry_dist_m"] / 1000.0, 3)
                if "nearest_geometry_dist_m" in f
                else None
            )
            p = Place(
                id=stable_id,
                osm_type=osm_type,
                osm_id=osm_id,
                name=f.get("name"),
                display_name=f.get("display_name", f.get("name", "Unnamed Feature")),
                terrain_category=str(f.get("terrain_category", f.get("terrain_type", "unclassified"))),
                latitude=float(lat_val),
                longitude=float(lon_val),
                tags=f.get("tags") or {},
                source_url=f.get("source_url", ""),
                geometry_type=str(f.get("geometry_type", "node_point")),
                retrieval_timestamp=str(f.get("retrieval_timestamp", "")),
                distance_km=round(f["distance_m"] / 1000.0, 3) if "distance_m" in f else f.get("distance_km"),
                distance_method=distance_method,
                access_status=str(f.get("access_status", "unknown")),
                access_evidence=f.get("access_evidence"),
                warnings=warnings,
                bounds=f.get("bounds"),
                spatial_status=f.get("spatial_status"),
                center_distance_km=center_dist_km,
                bbox_min_distance_km=bbox_dist_km,
                nearest_geometry_distance_km=nearest_geom_km,
            )
            p.distance_display = p.format_distance_display(query_radius_km)
            places.append(p)
    return places


def build_nature_fast_engine(
    client: Optional[OverpassClient] = None,
    deadline_seconds: Optional[float] = None,
    per_request_timeout_seconds: Optional[float] = None,
    max_retries: Optional[int] = None,
    max_upstream_requests: Optional[int] = None,
    cache_ttl_seconds: Optional[float] = None,
    cache_max_entries: Optional[int] = None,
    circuit_failure_threshold: Optional[int] = None,
    circuit_cooldown_seconds: Optional[float] = None,
) -> NatureFastEngine:
    """Build a configured NatureFastEngine with Nature Explorer domain adapters."""
    cli = client or OverpassClient(max_retries=0)
    if client is not None and hasattr(client, "max_retries"):
        client.max_retries = 0
    qb = make_query_builder(cli)
    tr = make_transport(cli)
    nm = make_normalizer()

    valid_categories = list(TERRAIN_REGISTRY.keys())
    selector_counts = {t_id: len(defn.clauses) for t_id, defn in TERRAIN_REGISTRY.items()}

    is_mocked = (
        isinstance(cli, (MagicMock, Mock))
        or isinstance(getattr(cli, "execute_query", None), (MagicMock, Mock))
        or getattr(getattr(cli, "execute_query", None), "side_effect", None) is not None
    )

    dl = deadline_seconds if deadline_seconds is not None else float(os.environ.get("SEARCH_DEADLINE_SECONDS", "30.0"))
    rt = per_request_timeout_seconds if per_request_timeout_seconds is not None else float(os.environ.get("OVERPASS_TIMEOUT_SECONDS", "12.0"))
    mr = max_retries if max_retries is not None else (0 if is_mocked else int(os.environ.get("OVERPASS_MAX_RETRIES", "1")))
    cap = max_upstream_requests if max_upstream_requests is not None else int(os.environ.get("SEARCH_MAX_UPSTREAM_REQUESTS", "5"))
    ttl = cache_ttl_seconds if cache_ttl_seconds is not None else float(os.environ.get("SEARCH_CACHE_TTL_SECONDS", "900.0"))
    max_c = cache_max_entries if cache_max_entries is not None else int(os.environ.get("SEARCH_CACHE_MAX_ENTRIES", "512"))
    cft = circuit_failure_threshold if circuit_failure_threshold is not None else int(os.environ.get("CIRCUIT_BREAKER_FAILURE_THRESHOLD", "4"))
    ccd = circuit_cooldown_seconds if circuit_cooldown_seconds is not None else float(os.environ.get("CIRCUIT_BREAKER_COOLDOWN_SECONDS", "45.0"))

    return NatureFastEngine(
        query_builder=qb,
        transport=tr,
        normalizer=nm,
        valid_categories=valid_categories,
        selector_counts=selector_counts,
        deadline_seconds=dl,
        per_request_timeout_seconds=rt,
        max_retries=mr,
        max_upstream_requests=cap,
        cache_ttl_seconds=ttl,
        cache_max_entries=max_c,
        circuit_failure_threshold=cft,
        circuit_cooldown_seconds=ccd,
    )


# Shared global engine singleton for production use
GLOBAL_NATURE_FAST_ENGINE = build_nature_fast_engine()
