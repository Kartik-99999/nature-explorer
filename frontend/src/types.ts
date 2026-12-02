export interface PresetLocation {
  id: string;
  label: string;
  query: string;
  latitude: number;
  longitude: number;
  region: string;
}

export interface TerrainCategoryMeta {
  id: string;
  display_name: string;
  singular_name: string;
  description: string;
  element_types: string[];
  color: string;
  fill: string;
  is_hydro: boolean;
  symbol: string;
}

export interface BoundingBox {
  min_lon: number;
  min_lat: number;
  max_lon: number;
  max_lat: number;
}

export interface FeatureFlags {
  default_ranking_mode: 'closest' | 'recommended';
  valid_ranking_modes: ('closest' | 'recommended')[];
  enable_relevance_ranking: boolean;
  enable_presentation_diversity: boolean;
  enable_hybrid_routing: boolean;
  enable_topographic_badges: boolean;
}

export interface ConfigResponse {
  presets: PresetLocation[];
  terrains: TerrainCategoryMeta[];
  default_terrains: string[];
  defaults: FeatureFlags;
  offline_coverage: {
    available: boolean;
    error: string | null;
    coverage_bbox: BoundingBox | null;
    manifest: Record<string, unknown> | null;
  };
}

export interface PlaceEvidenceProfile {
  place_id: string;
  classification: {
    tier: string;
    matched_category: string;
    primary_tags: Record<string, string>;
    sub_tags: Record<string, string>;
    rule_id: string;
    is_conflicted: boolean;
    conflict_details: string | null;
  };
  spatial: {
    precision_tier: string;
    geometry_type: string;
    estimated_uncertainty_radius_m: number;
    is_boundary_approximate: boolean;
    disclaimer: string;
  };
  access: {
    verification_tier: string;
    raw_status: string;
    positive_tags: Record<string, string>;
    restriction_tags: Record<string, string>;
    disclaimer: string;
  };
  prominence: {
    tier: string;
    is_named: boolean;
    has_elevation: boolean;
    elevation_m: number | null;
    is_protected_area: boolean;
    is_tourist_attraction: boolean;
  };
  eligibility?: {
    place_id: string;
    status: string;
    is_eligible: boolean;
    reason_code: string;
    explanation: string;
    trigger_tags: Record<string, string>;
  };
  reason_codes: string[];
  audit_notes: string[];
}

export interface RelevanceScoreBreakdown {
  proximity_score: number;
  prominence_score: number;
  evidence_score: number;
  access_score: number;
  composite_score: number;
  reason_codes: string[];
}

export interface TopographicContextData {
  elevation_m: number | null;
  elevation_source: string;
  topographic_category: string;
  relative_dominance_m: number | null;
  is_viewpoint_indicated: boolean;
  safety_advisory: string;
  local_relief_ranking: number | null;
}

export interface TopographicPresentationData {
  should_render: boolean;
  elevation_display: string | null;
  elevation_provenance: string;
  category_badge: string | null;
  local_rank_display: string | null;
  relative_relief_display: string | null;
  viewpoint_badge: string | null;
  viewpoint_evidence: string | null;
  safety_advisory: string;
  context: TopographicContextData;
}

export interface EnrichedPlace {
  id: string;
  osm_type: 'node' | 'way' | 'relation';
  osm_id: number;
  name: string | null;
  display_name: string;
  terrain_category: string;
  latitude: number;
  longitude: number;
  tags: Record<string, string>;
  source_url: string;
  google_maps_url: string;
  geometry_type: string;
  retrieval_timestamp: string;
  distance_km: number | null;
  distance_method: string;
  distance_display: string;
  access_status: 'public' | 'permissive' | 'restricted' | 'unknown';
  access_evidence: string | null;
  warnings: string[];
  bounds?: [number, number, number, number];
  spatial_status?: string;
  center_distance_km?: number;
  bbox_min_distance_km?: number;
  nearest_geometry_distance_km?: number;
  carto_style: {
    color: string;
    fill: string;
    is_hydro: boolean;
    symbol?: string;
  };
  evidence: PlaceEvidenceProfile;
  relevance?: RelevanceScoreBreakdown;
  topographic?: TopographicPresentationData | null;
}

export type RoutingModeKey =
  | 'offline_full_results'
  | 'offline_full_empty'
  | 'offline_partial'
  | 'live_fallback_out_of_coverage'
  | 'live_fallback_index_unavailable'
  | 'live_error'
  | 'live_default';

export interface RoutingInfo {
  mode: RoutingModeKey;
  headline: string;
  hybrid_requested: boolean;
  backend_used: string;
  is_offline: boolean;
  confirmed_in_coverage: boolean;
  coverage_status: string | null;
  coverage_overlap_ratio: number | null;
  offline_index_status: string | null;
  fallback_reason: string | null;
  empty_result_reason: string | null;
  index_error: string | null;
  coverage_bbox: BoundingBox | null;
}

export interface TopographySummaryPeak {
  id: string;
  name: string;
  elevation_m: number;
  elevation_source: string;
  elevation_display: string | null;
  topographic_category: string;
  local_relief_ranking: number | null;
  relative_dominance_m: number | null;
  local_rank_display: string | null;
  is_viewpoint_indicated: boolean;
}

export interface TopographySummary {
  enabled: boolean;
  elevated_count?: number;
  viewpoint_count?: number;
  min_elevation_m?: number | null;
  max_elevation_m?: number | null;
  median_elevation_m?: number | null;
  terminology_note?: string;
  peaks?: TopographySummaryPeak[];
}

export interface CandidateFunnel {
  stage_counts: Record<string, number>;
  exclusions_and_rescues: Record<string, number>;
  conservation_verified: boolean;
  audit_notes: string[];
}

export interface SearchResponse {
  status: string;
  resolved_label: string;
  query_center: {
    latitude: number;
    longitude: number;
  };
  radius_km: number;
  terrain_types: string[];
  ranking_mode: 'closest' | 'recommended';
  total_found: number;
  returned_count: number;
  deferred_count: number;
  ineligible_count: number;
  uncertain_count: number;
  diversity_applied: boolean;
  diversity_deferred_by_group: Record<string, number>;
  execution_time_ms: number;
  warnings: string[];
  error_message: string | null;
  telemetry: Record<string, unknown> | null;
  routing: RoutingInfo;
  funnel: CandidateFunnel | null;
  topography_summary: TopographySummary;
  places: EnrichedPlace[];
  deferred_places: EnrichedPlace[];
  ineligible_places: EnrichedPlace[];
  uncertain_places: EnrichedPlace[];
}

export interface SearchRequestPayload {
  location?: string;
  latitude?: number;
  longitude?: number;
  radius_km: number;
  terrain_types: string[];
  limit: number;
  ranking_mode: 'closest' | 'recommended';
  enable_presentation_diversity: boolean;
  enable_hybrid_routing: boolean;
  enable_topographic_badges: boolean;
  use_cache?: boolean;
}

export interface GeometryResolutionResult {
  osm_type: string;
  osm_id: number;
  outcome:
    | 'UNRESOLVED'
    | 'RESOLVED_INSIDE'
    | 'RESOLVED_OUTSIDE'
    | 'FAILED_INCONCLUSIVE'
    | 'DECLINED_COMPLEXITY'
    | 'CIRCUIT_OPEN';
  measured_min_distance_m: number | null;
  query_radius_m: number;
  is_verified_inside: boolean;
  explanation: string;
  coordinates_count: number;
  timestamp: string;
  cache_hit: boolean;
  error: string | null;
}

export type LedgerTab = 'eligible' | 'deferred' | 'quarantined' | 'uncertain' | 'funnel';
export type PlaceSortKey = 'mode' | 'distance' | 'name' | 'category';
