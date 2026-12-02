"""Search orchestration service for Nature Explorer.

This module coordinates the geographic discovery pipeline:
validates requests, constructs Overpass queries, fetches raw OSM data,
normalizes entities, deduplicates by OSM identity, calculates straight-line distances,
filters strictly within the declared radius, ranks deterministically, and returns
a structured SearchResult envelope.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Sequence

from dataclasses import asdict
from config.settings import (
    DEFAULT_RANKING_MODE,
    DIVERSITY_LOCAL_CELL_SIZE_KM,
    DIVERSITY_MAX_PER_LOCAL_GROUP,
    DIVERSITY_MAX_PER_NAME,
    DIVERSITY_NAMED_CELL_SIZE_KM,
    ENABLE_PRESENTATION_DIVERSITY,
    ENABLE_RELEVANCE_RANKING,
    VALID_RANKING_MODES,
)
from config.terrain_tags import validate_terrain_ids
from models.completeness import CandidateCompletenessFunnel
from models.place import Place, SearchResult
from nature_fast.engine import NatureFastEngine
from services.cache import GLOBAL_SEARCH_CACHE, SearchCache, build_cache_key
from services.deduplication import deduplicate_places
from services.distance import (
    calculate_haversine_distance,
    validate_coordinates,
)
from services.nature_fast_adapter import (
    GLOBAL_NATURE_FAST_ENGINE,
    build_nature_fast_engine,
    outcome_to_places,
)
from services.normalizer import normalize_elements
from services.overpass_client import (
    MAX_SEARCH_RADIUS_KM,
    OverpassCircuitBreakerError,
    OverpassClient,
    OverpassError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from services.presentation_diversity import apply_presentation_diversity
from services.ranking import partition_by_eligibility, rank_places_by_relevance

logger = logging.getLogger(__name__)

DEFAULT_SEARCH_LIMIT: int = 100
MAX_SEARCH_LIMIT: int = 500


def validate_search_request(
    latitude: float,
    longitude: float,
    radius_km: float,
    terrain_types: Sequence[str],
    limit: int,
) -> List[str]:
    """Validate all input arguments for a nature discovery search.

    Returns:
        List of validated terrain category IDs.

    Raises:
        ValueError: If any input parameter is invalid.
        TypeError: If coordinates or limit are of incorrect types.
    """
    validate_coordinates(latitude, longitude)

    if not isinstance(radius_km, (int, float)):
        raise TypeError(f"radius_km must be numeric, got {type(radius_km).__name__}")
    if radius_km <= 0:
        raise ValueError(f"Search radius must be strictly positive (> 0), got {radius_km}")
    if radius_km > MAX_SEARCH_RADIUS_KM:
        raise ValueError(
            f"Search radius {radius_km} km exceeds maximum allowed {MAX_SEARCH_RADIUS_KM} km"
        )

    if not isinstance(limit, int):
        raise TypeError(f"limit must be an integer, got {type(limit).__name__}")
    if limit <= 0:
        raise ValueError(f"Limit must be strictly positive (> 0), got {limit}")
    if limit > MAX_SEARCH_LIMIT:
        raise ValueError(f"Limit {limit} exceeds maximum allowed limit of {MAX_SEARCH_LIMIT}")

    validated_terrains = validate_terrain_ids(terrain_types)
    return validated_terrains


def search_places(
    latitude: float,
    longitude: float,
    radius_km: float,
    terrain_types: Sequence[str],
    limit: int = DEFAULT_SEARCH_LIMIT,
    overpass_client: Optional[OverpassClient] = None,
    use_cache: bool = True,
    cache: Optional[SearchCache] = None,
    engine: Optional[NatureFastEngine] = None,
    enable_presentation_diversity: Optional[bool] = None,
    enable_relevance_ranking: Optional[bool] = None,
    ranking_mode: Optional[str] = None,
) -> SearchResult:
    """Execute end-to-end nearby nature discovery powered by NATURE-FAST.

    Pipeline stages:
    1. Validate request parameters.
    2. Check L1 / L2 caches.
    3. Determine query plan via cost estimation heuristic.
    4. Execute requests under shared 30s deadline with bounded retries and circuit breaking.
    5. Aggregate and normalize discovered elements.
    6. Filter by representative-point distance and limit (optionally applying presentation diversity).
    7. Return structured SearchResult envelope with full telemetry.
    """
    validated_terrains = validate_search_request(
        latitude, longitude, radius_km, terrain_types, limit
    )

    use_diversity = (
        ENABLE_PRESENTATION_DIVERSITY
        if enable_presentation_diversity is None
        else enable_presentation_diversity
    )

    # Resolve ranking mode: explicit ranking_mode takes precedence, then legacy flag, then default
    if ranking_mode is not None:
        effective_mode = ranking_mode.strip().lower()
        if effective_mode not in VALID_RANKING_MODES:
            raise ValueError(
                f"Unknown ranking_mode: '{ranking_mode}'. Valid options are: {', '.join(VALID_RANKING_MODES)}"
            )
    elif enable_relevance_ranking is not None:
        effective_mode = "recommended" if enable_relevance_ranking else "closest"
    else:
        effective_mode = "recommended" if ENABLE_RELEVANCE_RANKING else DEFAULT_RANKING_MODE

    cache_inst = cache or GLOBAL_SEARCH_CACHE
    cache_key = build_cache_key(latitude, longitude, radius_km, validated_terrains, limit)
    if use_diversity:
        cache_key += ":div1"
    if effective_mode == "recommended":
        cache_key += ":mode_rec"
    elif effective_mode != "closest":
        cache_key += f":mode_{effective_mode}"

    if use_cache and cache is not None:
        cached_result = cache.get(cache_key)
        if cached_result is not None:
            return cached_result

    engine_inst = engine or (
        build_nature_fast_engine(client=overpass_client)
        if overpass_client is not None
        else GLOBAL_NATURE_FAST_ENGINE
    )

    if not use_cache:
        # Clear engine cache for un-cached execution
        engine_inst.cache._l1.clear()
        engine_inst.cache._l2.clear()

    radius_m = int(round(radius_km * 1000.0))
    engine_limit = max(limit, DEFAULT_SEARCH_LIMIT) if (use_diversity or effective_mode == "recommended") else limit
    outcome = engine_inst.search(
        lat=latitude,
        lon=longitude,
        radius_m=radius_m,
        categories=validated_terrains,
        limit=engine_limit,
    )

    places = outcome_to_places(outcome.features, query_radius_km=radius_km)
    uncertain_places = outcome_to_places(outcome.uncertain_features, query_radius_km=radius_km)
    uncertain_count = len(uncertain_places)

    # Enforce mandatory eligibility policy across all ranking modes
    eligible_places, ineligible_places, profiles = partition_by_eligibility(places)
    ineligible_count = len(ineligible_places)

    if effective_mode == "recommended":
        ranking_res = rank_places_by_relevance(
            eligible_places,
            evidence_profiles=profiles,
            enforce_eligibility=False,  # Already partitioned above
        )
        places = ranking_res.ranked_places
    else:
        # Deterministic distance-only sorting on eligible candidates (closest-first with centroid tie-breaker)
        places = sorted(
            eligible_places,
            key=lambda p: (
                p.distance_km if p.distance_km is not None else float("inf"),
                p.center_distance_km if p.center_distance_km is not None else float("inf"),
                p.terrain_category,
                p.osm_type,
                p.osm_id,
            ),
        )

    if use_diversity:
        div_res = apply_presentation_diversity(
            places=places,
            limit=limit,
            max_per_name=DIVERSITY_MAX_PER_NAME,
            max_per_local_group=DIVERSITY_MAX_PER_LOCAL_GROUP,
            local_cell_size_km=DIVERSITY_LOCAL_CELL_SIZE_KM,
            named_cell_size_km=DIVERSITY_NAMED_CELL_SIZE_KM,
            preserve_input_order=(effective_mode == "recommended"),
        )
        final_places = div_res.primary_places
        deferred_places = div_res.deferred_places
        deferred_count = div_res.deferred_count
        diversity_applied = True
        diversity_deferred_by_group = div_res.deferred_counts_by_group
    else:
        final_places = places[:limit]
        deferred_places = []
        deferred_count = 0
        diversity_applied = False
        diversity_deferred_by_group = {}

    if outcome.completeness == "FAILED":
        err_msg = outcome.error_message or "Overpass query failed"
        err_low = err_msg.lower()
        if "circuit breaker" in err_low or "circuit is open" in err_low:
            raise OverpassCircuitBreakerError(err_msg)
        elif "timeout" in err_low or "timed out" in err_low or "deadline" in err_low or "504" in err_low:
            raise OverpassTimeoutError(err_msg)
        elif "429" in err_low or "rate limit" in err_low:
            raise OverpassRateLimitError(err_msg)
        elif "400" in err_low or "bad request" in err_low:
            raise OverpassQueryError(err_msg)
        else:
            raise OverpassError(err_msg)

    warnings: List[str] = []
    if outcome.completeness == "PARTIAL":
        status = "partial"
        recovered = outcome.completed_categories
        failed = list(outcome.failed_categories.keys())
        warnings.append(
            f"Combined query timed out. Recovered results for: {', '.join(recovered)}. "
            f"Failed categories: {', '.join(failed)}."
        )
    else:
        status = "success" if final_places else "empty"

    total_found = (
        0
        if status == "empty" and not deferred_places
        else (outcome.total_candidates if outcome.total_candidates > 0 else len(places))
    )
    returned_count = len(final_places)

    # Build Candidate Completeness Funnel ledger preserving conservation invariants
    total_candidates_count = outcome.total_candidates if outcome.total_candidates > 0 else (len(places) + ineligible_count)
    eligible_count = len(places)
    limit_truncated_count = max(0, eligible_count - (returned_count + deferred_count))

    extended_rescued = sum(
        1 for p in places
        if getattr(p, "distance_method", "").startswith("extended_geometry")
        or getattr(p, "spatial_status", "") == "EXTENDED_GEOMETRY_INTERSECTING"
        or any("intersects search circle" in w for w in p.warnings)
    )

    funnel_obj = CandidateCompletenessFunnel(
        stage_1_raw_elements=total_candidates_count,
        stage_2_validated_elements=total_candidates_count,
        stage_3_normalized_places=len(places) + ineligible_count,
        stage_4_unique_primitives=len(places) + ineligible_count,
        stage_5_radius_retained=(len(places) + ineligible_count) + uncertain_count,
        stage_6_cache_retained=len(places) + ineligible_count,
        stage_7_eligible_candidates=eligible_count,
        stage_8_primary_presented=returned_count,
        stage_9_diversity_deferred=deferred_count,
        stage_10_limit_truncated=limit_truncated_count,
        extended_geometry_rescued=extended_rescued,
        uncertain_cache_dropped=uncertain_count,
        ineligible_quarantined=ineligible_count,
        is_conservation_preserved=(returned_count + deferred_count + limit_truncated_count == eligible_count),
    )

    telemetry_dict = asdict(outcome.telemetry)

    res = SearchResult(
        places=final_places,
        total_found=total_found,
        returned_count=returned_count,
        query_center=(latitude, longitude),
        radius_km=radius_km,
        terrain_types=list(validated_terrains),
        execution_time_ms=outcome.telemetry.total_elapsed_ms,
        status=status,
        warnings=warnings,
        error_message=None,
        telemetry=telemetry_dict,
        deferred_places=deferred_places,
        deferred_count=deferred_count,
        diversity_applied=diversity_applied,
        diversity_deferred_by_group=diversity_deferred_by_group,
        ineligible_places=ineligible_places,
        ineligible_count=ineligible_count,
        uncertain_places=uncertain_places,
        uncertain_count=uncertain_count,
        ranking_mode=effective_mode,
        funnel=funnel_obj,
    )

    if use_cache and cache is not None:
        cache.set(cache_key, res)

    return res
