"""Pure serialization and domain enrichment helpers for the Nature Explorer Web API."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from config.settings import (
    DEFAULT_RANKING_MODE,
    ENABLE_HYBRID_SEARCH_ROUTING,
    ENABLE_PRESENTATION_DIVERSITY,
    ENABLE_RELEVANCE_RANKING,
    ENABLE_TOPOGRAPHIC_ELEVATION_BADGES,
    VALID_RANKING_MODES,
)
from config.terrain_tags import list_available_terrains
from models.evidence import PlaceEvidenceProfile
from models.place import Place, SearchResult
from services.evidence import evaluate_place_evidence
from services.ranking import RelevanceScoreBreakdown, compute_place_relevance
from services.terrain_elevation import (
    TopographicPresentation,
    enrich_places_with_topography,
)

# Shared quick location presets matching North India geographic coverage
NORTH_INDIA_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "sukhna_basin",
        "label": "Chandigarh (Sukhna Lake Basin)",
        "query": "30.7425, 76.8183",
        "latitude": 30.7425,
        "longitude": 76.8183,
        "region": "Chandigarh / Shivalik Piedmont",
    },
    {
        "id": "chandigarh_center",
        "label": "Chandigarh (Sector 17 Center)",
        "query": "30.7333, 76.7794",
        "latitude": 30.7333,
        "longitude": 76.7794,
        "region": "Chandigarh",
    },
    {
        "id": "kalka_gateway",
        "label": "Kalka, Haryana (Gateway to Hills)",
        "query": "30.8350, 76.9350",
        "latitude": 30.8350,
        "longitude": 76.9350,
        "region": "Haryana Foothills",
    },
    {
        "id": "morni_hills",
        "label": "Morni Hills, Panchkula (Tikkar Taal)",
        "query": "30.7000, 77.0800",
        "latitude": 30.7000,
        "longitude": 77.0800,
        "region": "Shivalik Range",
    },
    {
        "id": "kasauli_ridge",
        "label": "Kasauli Ridge, Himachal Pradesh",
        "query": "30.9013, 76.9649",
        "latitude": 30.9013,
        "longitude": 76.9649,
        "region": "Himachal Foothills",
    },
    {
        "id": "shimla_ridge",
        "label": "Shimla, Himachal Pradesh (Outside Pilot)",
        "query": "31.1048, 77.1734",
        "latitude": 31.1048,
        "longitude": 77.1734,
        "region": "Mid-Himalayas",
    },
    {
        "id": "dharamshala",
        "label": "Dharamshala, Himachal Pradesh (Outside Pilot)",
        "query": "32.2190, 76.3234",
        "latitude": 32.2190,
        "longitude": 76.3234,
        "region": "Dhauladhar Range",
    },
]

# Cartographic palette tokens synced with frontend/src/styles/tokens.css (WCAG AA Day Paper)
TERRAIN_CARTO_META: Dict[str, Dict[str, Any]] = {
    "rivers": {"color": "#0b5b85", "fill": "#dfedf6", "is_hydro": True, "symbol": "waves"},
    "streams": {"color": "#0f6885", "fill": "#e1f2f7", "is_hydro": True, "symbol": "wind"},
    "lakes": {"color": "#104975", "fill": "#dceaf5", "is_hydro": True, "symbol": "droplets"},
    "ponds": {"color": "#146985", "fill": "#e3f1f5", "is_hydro": True, "symbol": "droplet"},
    "springs": {"color": "#0e746b", "fill": "#ddf3f0", "is_hydro": True, "symbol": "sparkles"},
    "waterfalls": {"color": "#03679e", "fill": "#dfeff9", "is_hydro": True, "symbol": "arrow-down"},
    "hills_peaks": {"color": "#9a481b", "fill": "#f5e9df", "is_hydro": False, "symbol": "mountain"},
    "forests": {"color": "#1b6942", "fill": "#dfeee5", "is_hydro": False, "symbol": "trees"},
    "beaches": {"color": "#7d5320", "fill": "#f3ebdf", "is_hydro": False, "symbol": "umbrella"},
}


def serialize_terrain_definitions() -> List[Dict[str, Any]]:
    """Return UI-ready terrain category metadata from TERRAIN_REGISTRY."""
    items: List[Dict[str, Any]] = []
    for t in list_available_terrains():
        meta = TERRAIN_CARTO_META.get(
            t.id, {"color": "#415349", "fill": "#E8EDE7", "is_hydro": False, "symbol": "map-pin"}
        )
        items.append(
            {
                "id": t.id,
                "display_name": t.display_name,
                "singular_name": t.singular_name,
                "description": t.description,
                "element_types": list(t.element_types),
                "color": meta["color"],
                "fill": meta["fill"],
                "is_hydro": meta["is_hydro"],
                "symbol": meta["symbol"],
            }
        )
    return items


def serialize_feature_flags() -> Dict[str, Any]:
    """Return conservative production defaults for feature flags."""
    return {
        "default_ranking_mode": DEFAULT_RANKING_MODE,
        "valid_ranking_modes": list(VALID_RANKING_MODES),
        "enable_relevance_ranking": ENABLE_RELEVANCE_RANKING,
        "enable_presentation_diversity": ENABLE_PRESENTATION_DIVERSITY,
        "enable_hybrid_routing": ENABLE_HYBRID_SEARCH_ROUTING,
        "enable_topographic_badges": ENABLE_TOPOGRAPHIC_ELEVATION_BADGES,
    }


def load_manifest_summary(manifest_path: str = "data/osm/indexed/manifest.json") -> Optional[Dict[str, Any]]:
    """Safely read regional extraction manifest if available."""
    if not os.path.exists(manifest_path):
        return None
    try:
        with open(manifest_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def serialize_place_enriched(
    place: Place,
    query_radius_km: float,
    evidence_profile: Optional[PlaceEvidenceProfile] = None,
    score_breakdown: Optional[RelevanceScoreBreakdown] = None,
    topo_presentation: Optional[TopographicPresentation] = None,
) -> Dict[str, Any]:
    """Serialize a Place dataclass with non-mutating evidence, distance, and optional topography."""
    payload = place.to_dict()
    payload["distance_display"] = place.distance_display or place.format_distance_display(query_radius_km)
    payload["google_maps_url"] = (
        f"https://www.google.com/maps/search/?api=1&query={place.latitude:.6f},{place.longitude:.6f}"
    )
    meta = TERRAIN_CARTO_META.get(
        place.terrain_category, {"color": "#415349", "fill": "#E8EDE7", "is_hydro": False}
    )
    payload["carto_style"] = meta

    ev = evidence_profile or evaluate_place_evidence(place)
    payload["evidence"] = ev.to_dict()

    if score_breakdown is not None:
        payload["relevance"] = score_breakdown.to_dict()

    if topo_presentation is not None:
        payload["topographic"] = topo_presentation.to_dict()

    return payload


def classify_routing_state(
    result: SearchResult,
    coverage_bbox: Optional[Tuple[float, float, float, float]],
    hybrid_requested: bool,
) -> Dict[str, Any]:
    """Produce a clear, non-deceptive 4-way backend routing & coverage descriptor."""
    t = result.telemetry or {}
    backend_used = t.get("backend_used") or (
        "LIVE_OVERPASS_DEFAULT" if not hybrid_requested else "LIVE_OVERPASS"
    )
    coverage_status = t.get("coverage_status")
    coverage_overlap_ratio = t.get("coverage_overlap_ratio")
    offline_index_status = t.get("offline_index_status")
    fallback_reason = t.get("fallback_reason")
    empty_reason = t.get("empty_result_reason")
    confirmed_in_cov = bool(t.get("confirmed_in_coverage", False))

    if result.status == "error" or t.get("fallback_failed"):
        mode = "live_error"
        headline = "Upstream query unavailable"
    elif backend_used == "LIVE_OVERPASS_FALLBACK" and fallback_reason == "LOCAL_INDEX_UNAVAILABLE":
        mode = "live_fallback_index_unavailable"
        headline = "Local index unavailable — served via Live Overpass"
    elif backend_used == "LIVE_OVERPASS_FALLBACK" and fallback_reason == "OUT_OF_COVERAGE":
        mode = "live_fallback_out_of_coverage"
        headline = "Outside regional extract — served via Live Overpass"
    elif backend_used == "REGIONAL_OFFLINE_PARTIAL":
        mode = "offline_partial"
        headline = "Partial regional SQLite coverage (boundary intersects query)"
    elif backend_used == "REGIONAL_OFFLINE_SQLITE":
        if result.returned_count > 0:
            mode = "offline_full_results"
            headline = "Confirmed inside regional offline index"
        else:
            mode = "offline_full_empty"
            headline = "Confirmed in coverage — 0 matching tagged features"
    else:
        mode = "live_default"
        headline = "Standard Live Overpass Search"

    return {
        "mode": mode,
        "headline": headline,
        "hybrid_requested": hybrid_requested,
        "backend_used": backend_used,
        "is_offline": bool(t.get("is_offline", False)),
        "confirmed_in_coverage": confirmed_in_cov,
        "coverage_status": coverage_status,
        "coverage_overlap_ratio": coverage_overlap_ratio,
        "offline_index_status": offline_index_status,
        "fallback_reason": fallback_reason,
        "empty_result_reason": empty_reason,
        "index_error": t.get("index_error"),
        "coverage_bbox": (
            {
                "min_lon": coverage_bbox[0],
                "min_lat": coverage_bbox[1],
                "max_lon": coverage_bbox[2],
                "max_lat": coverage_bbox[3],
            }
            if coverage_bbox is not None
            else None
        ),
    }


def build_topography_summary(
    presentations: Dict[str, TopographicPresentation],
    places: Sequence[Place],
) -> Dict[str, Any]:
    """Summarize verified elevations and viewpoint counts without making false prominence claims."""
    elevated_entries: List[Dict[str, Any]] = []
    viewpoint_count = 0

    for place in places:
        pres = presentations.get(place.id)
        if not pres:
            continue
        if pres.context.is_viewpoint_indicated:
            viewpoint_count += 1
        if pres.context.elevation_m is not None:
            elevated_entries.append(
                {
                    "id": place.id,
                    "name": place.display_name,
                    "elevation_m": pres.context.elevation_m,
                    "elevation_source": pres.context.elevation_source,
                    "elevation_display": pres.elevation_display,
                    "topographic_category": pres.context.topographic_category.value,
                    "local_relief_ranking": pres.context.local_relief_ranking,
                    "relative_dominance_m": pres.context.relative_dominance_m,
                    "local_rank_display": pres.local_rank_display,
                    "is_viewpoint_indicated": pres.context.is_viewpoint_indicated,
                }
            )

    elevated_entries.sort(key=lambda item: (-item["elevation_m"], item["name"]))
    elevations = [item["elevation_m"] for item in elevated_entries]
    median_ele: Optional[float] = None
    if elevations:
        sorted_eles = sorted(elevations)
        median_ele = sorted_eles[len(sorted_eles) // 2]

    return {
        "enabled": True,
        "elevated_count": len(elevated_entries),
        "viewpoint_count": viewpoint_count,
        "min_elevation_m": min(elevations) if elevations else None,
        "max_elevation_m": max(elevations) if elevations else None,
        "median_elevation_m": median_ele,
        "terminology_note": (
            "Ordinal ranks measure elevation order strictly among peaks inside the current search "
            "results, not classical saddle-col topographic prominence."
        ),
        "peaks": elevated_entries,
    }


def serialize_search_response(
    result: SearchResult,
    resolved_label: str,
    hybrid_requested: bool,
    topography_requested: bool,
    coverage_bbox: Optional[Tuple[float, float, float, float]] = None,
) -> Dict[str, Any]:
    """Build complete Web API search JSON payload for Nature Explorer UI."""
    topo_map: Dict[str, TopographicPresentation] = {}
    if topography_requested and result.places:
        topo_map = enrich_places_with_topography(result.places)

    def _enrich_list(items: Sequence[Place], include_topo: bool = False) -> List[Dict[str, Any]]:
        enriched: List[Dict[str, Any]] = []
        for place in items:
            ev = evaluate_place_evidence(place)
            bd = compute_place_relevance(place, ev)
            topo = topo_map.get(place.id) if include_topo else None
            enriched.append(
                serialize_place_enriched(
                    place=place,
                    query_radius_km=result.radius_km,
                    evidence_profile=ev,
                    score_breakdown=bd,
                    topo_presentation=topo,
                )
            )
        return enriched

    funnel_payload = (
        result.funnel
        if isinstance(result.funnel, dict)
        else (result.funnel.to_dict() if result.funnel is not None else None)
    )

    return {
        "status": result.status,
        "resolved_label": resolved_label,
        "query_center": {
            "latitude": result.query_center[0],
            "longitude": result.query_center[1],
        },
        "radius_km": result.radius_km,
        "terrain_types": list(result.terrain_types),
        "ranking_mode": result.ranking_mode,
        "total_found": result.total_found,
        "returned_count": result.returned_count,
        "deferred_count": result.deferred_count,
        "ineligible_count": result.ineligible_count,
        "uncertain_count": result.uncertain_count,
        "diversity_applied": result.diversity_applied,
        "diversity_deferred_by_group": dict(result.diversity_deferred_by_group),
        "execution_time_ms": round(result.execution_time_ms, 2),
        "warnings": list(result.warnings),
        "error_message": result.error_message,
        "telemetry": result.telemetry,
        "routing": classify_routing_state(result, coverage_bbox, hybrid_requested),
        "funnel": funnel_payload,
        "topography_summary": (
            build_topography_summary(topo_map, result.places)
            if topography_requested
            else {"enabled": False}
        ),
        "places": _enrich_list(result.places, include_topo=topography_requested),
        "deferred_places": _enrich_list(result.deferred_places, include_topo=False),
        "ineligible_places": _enrich_list(result.ineligible_places, include_topo=False),
        "uncertain_places": _enrich_list(result.uncertain_places, include_topo=False),
    }
