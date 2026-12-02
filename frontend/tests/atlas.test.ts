import { describe, expect, it, vi } from 'vitest';
import { renderElevationDock } from '../src/elevationChart';
import {
  renderFunnelTabHtml,
  renderPlacesListHtml,
  renderRoutingBanner,
  renderSearchErrorPanelHtml,
  sortPlaces,
} from '../src/renderCards';
import { Terrain3DController } from '../src/terrain3d';
import type { EnrichedPlace, SearchResponse, TerrainCategoryMeta } from '../src/types';

function makePlace(overrides: Partial<EnrichedPlace> = {}): EnrichedPlace {
  return {
    id: 'node/1001',
    osm_type: 'node',
    osm_id: 1001,
    name: 'Karol Tibba',
    display_name: 'Karol Tibba',
    terrain_category: 'hills_peaks',
    latitude: 30.92,
    longitude: 77.08,
    tags: { natural: 'peak', ele: '2248' },
    source_url: 'https://www.openstreetmap.org/node/1001',
    google_maps_url: 'https://www.google.com/maps/search/?api=1&query=30.920000,77.080000',
    geometry_type: 'node_point',
    retrieval_timestamp: '2026-12-02T00:00:00Z',
    distance_km: 3.4,
    distance_method: 'exact_node_point',
    distance_display: '3.40 km (exact node point)',
    access_status: 'unknown',
    access_evidence: 'No explicit access tags recorded',
    warnings: [],
    carto_style: { color: '#8f4b1e', fill: '#f4e5d8', is_hydro: false },
    evidence: {
      place_id: 'node/1001',
      classification: {
        tier: 'STRONGLY_SUPPORTED_FACT',
        matched_category: 'hills_peaks',
        primary_tags: { natural: 'peak' },
        sub_tags: { ele: '2248' },
        rule_id: 'default_predicate',
        is_conflicted: false,
        conflict_details: null,
      },
      spatial: {
        precision_tier: 'EXACT_POINT',
        geometry_type: 'node_point',
        estimated_uncertainty_radius_m: 15,
        is_boundary_approximate: false,
        disclaimer: 'Exact OSM node coordinates.',
      },
      access: {
        verification_tier: 'UNVERIFIED',
        raw_status: 'unknown',
        positive_tags: {},
        restriction_tags: {},
        disclaimer: 'Access status unverified in OpenStreetMap.',
      },
      prominence: {
        tier: 'LOCAL_NAMED',
        is_named: true,
        has_elevation: true,
        elevation_m: 2248,
        is_protected_area: false,
        is_tourist_attraction: false,
      },
      eligibility: {
        place_id: 'node/1001',
        status: 'ELIGIBLE',
        is_eligible: true,
        reason_code: 'POLICY_ELIGIBLE_UNVERIFIED_UNCERTAIN',
        explanation: 'Unverified access remains inspectable with safety notice.',
        trigger_tags: {},
      },
      reason_codes: ['POLICY_ELIGIBLE_UNVERIFIED_UNCERTAIN'],
      audit_notes: [],
    },
    ...overrides,
  };
}

function makeSearchResponse(overrides: Partial<SearchResponse> = {}): SearchResponse {
  return {
    status: 'success',
    resolved_label: 'Chandigarh, India',
    query_center: { latitude: 30.7425, longitude: 76.8183 },
    radius_km: 10,
    terrain_types: ['hills_peaks', 'lakes'],
    ranking_mode: 'closest',
    total_found: 1,
    returned_count: 1,
    deferred_count: 0,
    ineligible_count: 0,
    uncertain_count: 0,
    diversity_applied: false,
    diversity_deferred_by_group: {},
    execution_time_ms: 12.4,
    warnings: [],
    error_message: null,
    telemetry: { strategy: 'OFFLINE_REGIONAL', cache_status: 'LOCAL_INDEX', upstream_requests: 0 },
    routing: {
      mode: 'offline_full_results',
      headline: 'Confirmed inside regional offline index',
      hybrid_requested: true,
      backend_used: 'REGIONAL_OFFLINE_SQLITE',
      is_offline: true,
      confirmed_in_coverage: true,
      coverage_status: 'FULL_COVERAGE',
      coverage_overlap_ratio: 1.0,
      offline_index_status: 'AVAILABLE',
      fallback_reason: null,
      empty_result_reason: null,
      index_error: null,
      coverage_bbox: { min_lon: 76.5, min_lat: 30.5, max_lon: 77.25, max_lat: 31.05 },
    },
    funnel: {
      stage_counts: {
        stage_1_raw_elements: 25,
        stage_7_eligible_candidates: 20,
        stage_8_primary_presented: 1,
      },
      exclusions_and_rescues: { extended_geometry_rescued: 2, ineligible_quarantined: 5 },
      conservation_verified: true,
      audit_notes: [],
    },
    topography_summary: { enabled: false },
    places: [makePlace()],
    deferred_places: [],
    ineligible_places: [],
    uncertain_places: [],
    ...overrides,
  };
}

describe('Nature Explorer Frontend Renderers', () => {
  const terrainMap = new Map<string, TerrainCategoryMeta>([
    [
      'hills_peaks',
      {
        id: 'hills_peaks',
        display_name: 'Hills & Peaks',
        singular_name: 'Peak / Hill',
        description: 'Summits',
        element_types: ['node'],
        color: '#8f4b1e',
        fill: '#f4e5d8',
        is_hydro: false,
        symbol: 'mountain',
      },
    ],
  ]);

  it('distinguishes all four hybrid routing states cleanly without silent empty traps', () => {
    const fullRes = renderRoutingBanner(makeSearchResponse());
    expect(fullRes.html).toContain('Regional Offline Index — Full Coverage');

    const fullEmpty = renderRoutingBanner(
      makeSearchResponse({
        returned_count: 0,
        routing: { ...makeSearchResponse().routing, mode: 'offline_full_empty' },
      }),
    );
    expect(fullEmpty.tone).toBe('warning');
    expect(fullEmpty.html).toContain('Confirmed Inside Regional Coverage — 0 Tagged Matches');

    const outCov = renderRoutingBanner(
      makeSearchResponse({
        routing: { ...makeSearchResponse().routing, mode: 'live_fallback_out_of_coverage' },
      }),
    );
    expect(outCov.tone).toBe('info');
    expect(outCov.html).toContain('Outside Regional Coverage');

    const badIdx = renderRoutingBanner(
      makeSearchResponse({
        routing: {
          ...makeSearchResponse().routing,
          mode: 'live_fallback_index_unavailable',
          index_error: 'File corrupted',
        },
      }),
    );
    expect(badIdx.tone).toBe('warning');
    expect(badIdx.html).toContain('File corrupted');
  });

  it('escapes HTML safely and renders topographic elevation without fake prominence wording', () => {
    const xssPeak = makePlace({
      id: 'node/999',
      display_name: '<script>alert(1)</script> Peak',
      topographic: {
        should_render: true,
        elevation_display: '2,248 m (OSM verified)',
        elevation_provenance: 'OSM tag verified metres',
        category_badge: '🏔️ Major Mountain Summit (>2,000m)',
        local_rank_display: 'Local Elevation Rank: #1 among nearby peaks',
        relative_relief_display: '+340 m relative to local median summit',
        viewpoint_badge: '🌅 Scenic Viewpoint / Lookout',
        viewpoint_evidence: 'Tagged tourism=viewpoint in OSM',
        safety_advisory:
          'High elevation and steep terrain involve significant exposure and hazards.',
        context: {
          elevation_m: 2248,
          elevation_source: 'tag_verified_metres',
          topographic_category: 'MAJOR_SUMMIT',
          relative_dominance_m: 340,
          is_viewpoint_indicated: true,
          safety_advisory:
            'High elevation and steep terrain involve significant exposure and hazards.',
          local_relief_ranking: 1,
        },
      },
    });

    const html = renderPlacesListHtml({
      places: [xssPeak],
      tab: 'eligible',
      sortKey: 'mode',
      rankingMode: 'closest',
      terrainMetaById: terrainMap,
      selectedPlaceId: null,
      probeStates: new Map(),
    });

    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt; Peak');
    expect(html).toContain('data-testid="topo-panel"');
    expect(html).toContain('terrain-medallion');
    expect(html).toContain('2,248 m (OSM verified)');
    expect(html).toContain('Local Elevation Rank: #1 among nearby peaks');
    expect(html).not.toContain('Prominence');
    expect(html).toContain('High elevation and steep terrain involve significant exposure and hazards');
  });

  it('renders on-demand probe controls on uncertain tab and honors sorting', () => {
    const pFar = makePlace({ id: 'node/2', display_name: 'Alpha Summit', distance_km: 8.2 });
    const pNear = makePlace({ id: 'node/1', display_name: 'Zeta Ridge', distance_km: 1.4 });

    expect(sortPlaces([pFar, pNear], 'distance').map((p) => p.id)).toEqual(['node/1', 'node/2']);
    expect(sortPlaces([pNear, pFar], 'name').map((p) => p.display_name)).toEqual([
      'Alpha Summit',
      'Zeta Ridge',
    ]);

    const uncertainHtml = renderPlacesListHtml({
      places: [pFar],
      tab: 'uncertain',
      sortKey: 'mode',
      rankingMode: 'closest',
      terrainMetaById: terrainMap,
      selectedPlaceId: null,
      probeStates: new Map(),
    });
    expect(uncertainHtml).toContain('Verify Exact Geometry');
    expect(uncertainHtml).toContain('data-probe-place-id="node/2"');

    const funnelHtml = renderFunnelTabHtml(makeSearchResponse());
    expect(funnelHtml).toContain('VERIFIED');
    expect(funnelHtml).toContain('REGIONAL_OFFLINE_SQLITE');

    const probeResolvedHtml = renderPlacesListHtml({
      places: [pFar, pNear],
      tab: 'uncertain',
      sortKey: 'mode',
      rankingMode: 'closest',
      terrainMetaById: terrainMap,
      selectedPlaceId: null,
      probeStates: new Map([
        [
          'node/2',
          {
            osm_type: 'node',
            osm_id: 2,
            outcome: 'RESOLVED_INSIDE',
            measured_min_distance_m: 8120,
            query_radius_m: 10000,
            is_verified_inside: true,
            explanation: 'Polygon vertex lies inside radius.',
            coordinates_count: 14,
            timestamp: '2026-12-02T00:00:00Z',
            cache_hit: false,
            error: null,
          },
        ],
        [
          'node/1',
          {
            osm_type: 'node',
            osm_id: 1,
            outcome: 'DECLINED_COMPLEXITY',
            measured_min_distance_m: null,
            query_radius_m: 10000,
            is_verified_inside: false,
            explanation: 'Too many member ways.',
            coordinates_count: 0,
            timestamp: '2026-12-02T00:00:00Z',
            cache_hit: false,
            error: null,
          },
        ],
      ]),
    });
    expect(probeResolvedHtml).toContain('Verified Inside Search Radius');
    expect(probeResolvedHtml).toContain('Skipped (Geometry Too Complex)');
    expect(probeResolvedHtml).not.toContain('>RESOLVED_INSIDE');
    expect(probeResolvedHtml).not.toContain('>DECLINED_COMPLEXITY');
  });

  it('renders docked elevation profile only when enabled and invokes selection callback', () => {
    const host = document.createElement('div');
    const onSelect = vi.fn();

    renderElevationDock(host, { enabled: false }, null, onSelect);
    expect(host.hidden).toBe(true);

    renderElevationDock(
      host,
      {
        enabled: true,
        elevated_count: 1,
        median_elevation_m: 2248,
        max_elevation_m: 2248,
        min_elevation_m: 2248,
        terminology_note: 'Ordinal rank among returned peaks only.',
        peaks: [
          {
            id: 'node/1001',
            name: 'Karol Tibba',
            elevation_m: 2248,
            elevation_source: 'tag_verified_metres',
            elevation_display: '2,248 m',
            topographic_category: 'MAJOR_SUMMIT',
            local_relief_ranking: 1,
            relative_dominance_m: 0,
            local_rank_display: 'Local Elevation Rank: #1',
            is_viewpoint_indicated: true,
          },
        ],
      },
      null,
      onSelect,
    );

    expect(host.hidden).toBe(false);
    expect(host.querySelector('.ridge-profile-svg')).not.toBeNull();
    expect(host.querySelector('.ridge-contour-path')).not.toBeNull();

    const btn = host.querySelector<HTMLButtonElement>('[data-peak-id="node/1001"]');
    expect(btn).not.toBeNull();
    btn?.click();
    expect(onSelect).toHaveBeenCalledWith('node/1001');

    const svgNode = host.querySelector<SVGGElement>('[data-svg-peak-id="node/1001"]');
    expect(svgNode).not.toBeNull();
    svgNode?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    expect(onSelect).toHaveBeenCalledTimes(2);
  });

  it('renders multi-peak ridge profile with distinct summit nodes and XSS-safe labels', () => {
    const host = document.createElement('div');
    const onSelect = vi.fn();

    renderElevationDock(
      host,
      {
        enabled: true,
        elevated_count: 2,
        median_elevation_m: 1920,
        max_elevation_m: 2040,
        min_elevation_m: 1800,
        terminology_note: 'Ordinal rank among returned peaks only.',
        peaks: [
          {
            id: 'node/10',
            name: 'Kasauli Peak',
            elevation_m: 1908,
            elevation_source: 'tag_verified_metres',
            elevation_display: '1,908 m',
            topographic_category: 'PROMINENT_REGIONAL_PEAK',
            local_relief_ranking: 1,
            relative_dominance_m: 0,
            local_rank_display: 'Local Elevation Rank: #1',
            is_viewpoint_indicated: true,
          },
          {
            id: 'node/20',
            name: '<img src=x onerror=alert(1)> Hill',
            elevation_m: 2040,
            elevation_source: 'tag_verified_metres',
            elevation_display: '2,040 m',
            topographic_category: 'MAJOR_SUMMIT',
            local_relief_ranking: 2,
            relative_dominance_m: 120,
            local_rank_display: 'Local Elevation Rank: #2',
            is_viewpoint_indicated: false,
          },
        ],
      },
      'node/10',
      onSelect,
    );

    expect(host.querySelectorAll('img')).toHaveLength(0);
    expect(host.querySelector('.peak-bar-name')?.textContent).toBe('Kasauli Peak');
    expect(host.querySelectorAll('.peak-bar-name')[1]?.textContent).toBe('<img src=x onerror=alert(1)> Hill');
    expect(host.querySelectorAll('[data-peak-id]')).toHaveLength(2);
    expect(host.querySelectorAll('[data-svg-peak-id]')).toHaveLength(2);
    expect(host.querySelector('[data-peak-id="node/10"]')?.getAttribute('aria-pressed')).toBe('true');
  });

  it('renders offline SQLite recovery action when Overpass fails with 503 inside local bounds', () => {
    const htmlIn = renderSearchErrorPanelHtml({
      message: 'Upstream OpenStreetMap Overpass circuit breaker is temporarily OPEN to protect public servers.',
      code: 'CIRCUIT_BREAKER_OPEN',
      status: 503,
      details: {
        detail: 'rivers: Connection timed out',
        offline_index_available: true,
        within_offline_coverage: true,
        coverage_status: 'FULL_COVERAGE',
      },
      offlineAvailable: true,
      hybridAlreadyEnabled: false,
    });
    expect(htmlIn).toContain('Use Regional Offline SQLite');
    expect(htmlIn).toContain('id="error-use-offline-btn"');
    expect(htmlIn).toContain('id="error-retry-live-btn"');
    expect(htmlIn).toContain('local North India SQLite extract');

    const htmlAfter = renderSearchErrorPanelHtml({
      message: 'Upstream error <script>bad()</script>',
      code: 'CIRCUIT_BREAKER_OPEN',
      status: 503,
      offlineAvailable: true,
      hybridAlreadyEnabled: true,
    });
    expect(htmlAfter).not.toContain('<script>');
    expect(htmlAfter).not.toContain('id="error-use-offline-btn"');
    expect(htmlAfter).toContain('id="error-retry-live-btn"');
  });

  it('blocks dead-end offline toggle and offers jump-to-Chandigarh recovery when Overpass fails outside bounds', () => {
    const htmlOutOfCovDefault = renderSearchErrorPanelHtml({
      message: 'Upstream OpenStreetMap Overpass circuit breaker is temporarily OPEN to protect public servers.',
      code: 'CIRCUIT_BREAKER_OPEN',
      status: 503,
      details: {
        detail: 'Circuit breaker OPEN',
        offline_index_available: true,
        within_offline_coverage: false,
        coverage_status: 'OUT_OF_COVERAGE',
        hybrid_routing: false,
      },
      offlineAvailable: true,
      hybridAlreadyEnabled: false,
    });
    expect(htmlOutOfCovDefault).not.toContain('id="error-use-offline-btn"');
    expect(htmlOutOfCovDefault).toContain('id="error-jump-offline-btn"');
    expect(htmlOutOfCovDefault).toContain('Explore Chandigarh Offline (SQLite)');
    expect(htmlOutOfCovDefault).toContain('id="error-retry-live-btn"');

    const htmlOutOfCovHybrid = renderSearchErrorPanelHtml({
      message: 'Coordinates lie outside the local SQLite extract.',
      code: 'CIRCUIT_BREAKER_OPEN',
      status: 503,
      details: {
        detail: 'Circuit breaker OPEN',
        offline_index_available: true,
        within_offline_coverage: false,
        coverage_status: 'OUT_OF_COVERAGE',
        fallback_reason: 'OUT_OF_COVERAGE',
        hybrid_routing: true,
      },
      offlineAvailable: true,
      hybridAlreadyEnabled: true,
    });
    expect(htmlOutOfCovHybrid).not.toContain('id="error-use-offline-btn"');
    expect(htmlOutOfCovHybrid).toContain('id="error-jump-offline-btn"');
    expect(htmlOutOfCovHybrid).toContain('outside the local Kalka–Morni–Chandigarh SQLite bounds');

    const liveErrBanner = renderRoutingBanner(
      makeSearchResponse({
        status: 'error',
        error_message: 'Live Overpass circuit OPEN',
        routing: {
          ...makeSearchResponse().routing,
          mode: 'live_error',
          fallback_reason: 'OUT_OF_COVERAGE',
          coverage_status: 'OUT_OF_COVERAGE',
        },
      }),
    );
    expect(liveErrBanner.tone).toBe('error');
    expect(liveErrBanner.html).toContain('id="live-error-jump-offline-btn"');
    expect(liveErrBanner.html).toContain('id="live-error-retry-btn"');
  });

  it('renders keyboard-accessible card buttons, empty-state recovery actions, and valid SVG group role', () => {
    const html = renderPlacesListHtml({
      places: [makePlace({ id: 'node/77', display_name: 'Kasauli Trailhead' })],
      tab: 'eligible',
      sortKey: 'mode',
      rankingMode: 'closest',
      terrainMetaById: terrainMap,
      selectedPlaceId: 'node/77',
      probeStates: new Map(),
    });
    expect(html).toContain('class="place-select-btn"');
    expect(html).toContain('data-select-place-id="node/77"');
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain('for Kasauli Trailhead');
    expect(html).toContain('(opens in new tab)');

    const emptyHtml = renderPlacesListHtml({
      places: [],
      tab: 'eligible',
      sortKey: 'mode',
      rankingMode: 'closest',
      terrainMetaById: terrainMap,
      selectedPlaceId: null,
      probeStates: new Map(),
    });
    expect(emptyHtml).toContain('id="empty-expand-radius-btn"');
    expect(emptyHtml).toContain('id="empty-reset-terrains-btn"');

    const host = document.createElement('div');
    renderElevationDock(
      host,
      {
        enabled: true,
        elevated_count: 1,
        median_elevation_m: 1900,
        max_elevation_m: 1900,
        min_elevation_m: 1900,
        terminology_note: 'Ordinal rank among returned peaks only.',
        peaks: [
          {
            id: 'node/1',
            name: 'Summit One',
            elevation_m: 1900,
            elevation_source: 'tag_verified_metres',
            elevation_display: '1,900 m',
            topographic_category: 'PROMINENT_REGIONAL_PEAK',
            local_relief_ranking: 1,
            relative_dominance_m: 0,
            local_rank_display: 'Local Elevation Rank: #1',
            is_viewpoint_indicated: false,
          },
        ],
      },
      null,
      vi.fn(),
    );
    expect(host.querySelector('.ridge-profile-svg')?.getAttribute('role')).toBe('group');
    expect(host.querySelector('.ridge-hit-target')).not.toBeNull();
    expect(host.querySelector('.elevation-peaks-strip')?.getAttribute('role')).toBe('group');
  });

  it('initializes Terrain3DController safely without WebGL and tracks diagnostics across presets', () => {
    const host = document.createElement('div');
    const onSelect = vi.fn();
    const onPresetChange = vi.fn();
    const ctrl = new Terrain3DController(host, onSelect, onPresetChange);

    ctrl.renderSearchScene({
      centerLat: 30.7425,
      centerLon: 76.8183,
      centerLabel: 'Chandigarh (Sukhna Lake Basin)',
      radiusKm: 10,
      places: [makePlace({ id: 'node/1001', display_name: 'Karol Tibba' })],
      coverageBbox: { min_lon: 76.5, min_lat: 30.5, max_lon: 77.25, max_lat: 31.05 },
    });
    ctrl.setCoverageVisible(false);
    ctrl.setReliefExaggeration(2.5);
    ctrl.setCameraPreset('oblique');
    ctrl.setActive(true);

    const diag = ctrl.getDiagnostics();
    expect(diag.isActive).toBe(true);
    expect(diag.placeCount).toBe(1);
    expect(diag.peakCount).toBe(1);
    expect(diag.exaggeration).toBe(2.5);
    expect(diag.preset).toBe('oblique');
    expect(diag.webglSupported).toBe(false);
    expect(host.querySelector('.terrain3d-fallback')).not.toBeNull();

    ctrl.dispose();
    expect(host.querySelector('.terrain3d-fallback')).toBeNull();
  });
});
