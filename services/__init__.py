"""Nature Explorer services package."""

from services.cache import (
    DEFAULT_CACHE_TTL_SECONDS,
    GLOBAL_SEARCH_CACHE,
    SearchCache,
    build_cache_key,
)
from services.deduplication import deduplicate_places
from services.distance import (
    EARTH_RADIUS_KM,
    calculate_haversine_distance,
    is_within_radius,
    validate_coordinates,
)
from services.evidence import (
    evaluate_access_evidence,
    evaluate_classification_evidence,
    evaluate_eligibility_policy,
    evaluate_place_evidence,
    evaluate_prominence_evidence,
    evaluate_spatial_evidence,
)
from services.geocoding import (
    GeocodingError,
    clear_geocode_cache,
    parse_coordinate_string,
    resolve_location,
)
from services.map_builder import (
    ACCESS_BADGE_STYLES,
    TERRAIN_COLORS,
    TERRAIN_ICONS,
    build_nature_map,
    create_feature_popup_html,
)
from services.nature_fast_adapter import (
    GLOBAL_NATURE_FAST_ENGINE,
    build_nature_fast_engine,
    outcome_to_places,
)
from services.normalizer import (
    evaluate_access,
    extract_representative_coordinates,
    format_display_name,
    normalize_element,
    normalize_elements,
)
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassClient,
    OverpassConnectionError,
    OverpassError,
    OverpassPayloadError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from services.presentation_diversity import (
    DiversityResult,
    apply_presentation_diversity,
    build_diversity_group_key,
    is_generic_name,
)
from services.ranking import (
    RelevanceRankingResult,
    RelevanceScoreBreakdown,
    calculate_proximity_score,
    compute_place_relevance,
    rank_places_by_relevance,
)
from services.reference_data import (
    DEFAULT_REFERENCE_DATASET_PATH,
    calculate_reference_distance,
    find_references_within_radius,
    get_reference_location,
    load_reference_dataset,
    resolve_reference_coordinates,
    save_reference_dataset,
)
from services.search import search_places, validate_search_request

__all__ = [
    "EARTH_RADIUS_KM",
    "calculate_haversine_distance",
    "is_within_radius",
    "validate_coordinates",
    "OverpassClient",
    "OverpassError",
    "OverpassQueryError",
    "OverpassTimeoutError",
    "OverpassRateLimitError",
    "OverpassCircuitBreakerError",
    "OverpassConnectionError",
    "OverpassPayloadError",
    "evaluate_access",
    "extract_representative_coordinates",
    "format_display_name",
    "normalize_element",
    "normalize_elements",
    "deduplicate_places",
    "search_places",
    "validate_search_request",
    "resolve_location",
    "parse_coordinate_string",
    "clear_geocode_cache",
    "GeocodingError",
    "build_nature_map",
    "create_feature_popup_html",
    "TERRAIN_COLORS",
    "TERRAIN_ICONS",
    "ACCESS_BADGE_STYLES",
    "SearchCache",
    "GLOBAL_SEARCH_CACHE",
    "build_cache_key",
    "DEFAULT_CACHE_TTL_SECONDS",
    "load_reference_dataset",
    "save_reference_dataset",
    "get_reference_location",
    "resolve_reference_coordinates",
    "calculate_reference_distance",
    "find_references_within_radius",
    "DEFAULT_REFERENCE_DATASET_PATH",
    "GLOBAL_NATURE_FAST_ENGINE",
    "build_nature_fast_engine",
    "outcome_to_places",
    "apply_presentation_diversity",
    "build_diversity_group_key",
    "is_generic_name",
    "DiversityResult",
    "evaluate_place_evidence",
    "evaluate_eligibility_policy",
    "evaluate_classification_evidence",
    "evaluate_spatial_evidence",
    "evaluate_access_evidence",
    "evaluate_prominence_evidence",
    "rank_places_by_relevance",
    "compute_place_relevance",
    "calculate_proximity_score",
    "RelevanceRankingResult",
    "RelevanceScoreBreakdown",
]
