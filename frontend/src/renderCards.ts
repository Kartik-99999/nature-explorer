import type { ApiErrorDetails } from './api';
import { accessIconSvg, terrainIconSvg, uiIconSvg } from './icons';
import type {
  EnrichedPlace,
  GeometryResolutionResult,
  LedgerTab,
  PlaceSortKey,
  SearchResponse,
  TerrainCategoryMeta,
} from './types';

function buildErrorRecoveryActionsHtml(options: {
  offlineReady: boolean;
  withinCoverage?: boolean;
  hybridAlreadyEnabled?: boolean;
  useOfflineId: string;
  jumpOfflineId: string;
  retryId: string;
  includeRetry?: boolean;
}): string {
  const {
    offlineReady,
    withinCoverage,
    hybridAlreadyEnabled = false,
    useOfflineId,
    jumpOfflineId,
    retryId,
    includeRetry = true,
  } = options;

  let offlineActionBtn = '';
  if (offlineReady) {
    if (withinCoverage === false) {
      offlineActionBtn = `<button id="${jumpOfflineId}" type="button" class="btn-primary error-action-btn" data-error-action="true" data-jump-coords="30.7425, 76.8183" data-jump-radius="10">
          ${uiIconSvg('layers', 14, 'ui-icon')}
          <span>Explore Chandigarh Offline (SQLite)</span>
        </button>`;
    } else if (!hybridAlreadyEnabled) {
      offlineActionBtn = `<button id="${useOfflineId}" type="button" class="btn-primary error-action-btn" data-error-action="true">
          ${uiIconSvg('layers', 14, 'ui-icon')}
          <span>Use Regional Offline SQLite &amp; Search</span>
        </button>`;
    }
  }

  const retryBtn = includeRetry
    ? `<button id="${retryId}" type="button" class="btn-secondary error-action-btn" data-error-action="true">
        ${uiIconSvg('compass', 14, 'ui-icon')}
        <span>Retry Live Overpass</span>
      </button>`
    : '';

  if (!offlineActionBtn && !retryBtn) {
    return '';
  }
  return `<div class="error-recovery-actions">${offlineActionBtn}${retryBtn}</div>`;
}

export function renderSearchErrorPanelHtml(params: {
  message: string;
  code?: string;
  status?: number;
  details?: ApiErrorDetails;
  offlineAvailable?: boolean;
  hybridAlreadyEnabled?: boolean;
}): string {
  const code = params.code ?? 'SEARCH_ERROR';
  const isUpstreamError =
    code === 'CIRCUIT_BREAKER_OPEN' ||
    code.startsWith('OVERPASS_') ||
    code === 'GEOCODING_UPSTREAM_ERROR' ||
    (params.status != null && (params.status >= 500 || params.status === 429));

  const offlineReady = Boolean(
    params.details?.offline_index_available ?? params.offlineAvailable,
  );
  const inCoverage = params.details?.within_offline_coverage;
  const hybridActive = Boolean(
    params.details?.hybrid_routing ?? params.hybridAlreadyEnabled,
  );

  const heading =
    code === 'CIRCUIT_BREAKER_OPEN'
      ? 'Upstream Overpass Temporarily Paused (503)'
      : code === 'OVERPASS_RATE_LIMIT'
        ? 'Upstream Overpass Rate Limited (429)'
        : code === 'OVERPASS_TIMEOUT'
          ? 'Upstream Overpass Timed Out (504)'
          : 'Discovery Error';

  let offlineHint = '';
  if (offlineReady && isUpstreamError) {
    if (inCoverage === true && !hybridActive) {
      offlineHint =
        '<p class="error-recovery-note">These coordinates fall inside the local North India SQLite extract. Query locally in milliseconds without waiting on public Overpass.</p>';
    } else if (inCoverage === false) {
      offlineHint =
        '<p class="error-recovery-note">These coordinates lie outside the local Kalka–Morni–Chandigarh SQLite bounds (30.50°–31.05°N, 76.50°–77.25°E), so live OpenStreetMap Overpass is required. You can jump straight into the verified offline Chandigarh basin or retry live Overpass.</p>';
    } else if (!hybridActive) {
      offlineHint =
        '<p class="error-recovery-note">The regional offline SQLite extract is available locally for Kalka–Morni–Chandigarh (out-of-bounds queries will route to Overpass).</p>';
    }
  }

  const actionsRow = isUpstreamError
    ? buildErrorRecoveryActionsHtml({
        offlineReady,
        withinCoverage: inCoverage,
        hybridAlreadyEnabled: hybridActive,
        useOfflineId: 'error-use-offline-btn',
        jumpOfflineId: 'error-jump-offline-btn',
        retryId: 'error-retry-live-btn',
        includeRetry: true,
      })
    : '';

  const rawDetail = params.details?.detail
    ? `<details class="error-detail-toggle">
        <summary>Technical diagnostic (${escapeHtml(code)})</summary>
        <p class="error-detail-text mono-value">${escapeHtml(params.details.detail)}</p>
      </details>`
    : '';

  return `
    <div class="routing-notice" data-tone="error" role="alert">
      <div class="error-header-line">
        ${uiIconSvg('triangleAlert', 15, 'ui-icon')}
        <strong>${escapeHtml(heading)}</strong>
      </div>
      <p class="error-message-copy">${escapeHtml(params.message)}</p>
      ${offlineHint}
      ${actionsRow}
      ${rawDetail}
    </div>
  `;
}

export function escapeHtml(text: string): string {
  const map: Record<string, string> = {
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  };
  return String(text).replace(/[&<>"']/g, (ch) => map[ch] ?? ch);
}

const ACCESS_LABELS: Record<string, string> = {
  public: 'Public Access',
  permissive: 'Permissive Access',
  restricted: 'Restricted / Private',
  unknown: 'Access Unverified',
};

export function sortPlaces(
  places: readonly EnrichedPlace[],
  sortKey: PlaceSortKey,
): EnrichedPlace[] {
  const copy = [...places];
  if (sortKey === 'mode') {
    return copy;
  }
  if (sortKey === 'distance') {
    copy.sort((a, b) => (a.distance_km ?? Infinity) - (b.distance_km ?? Infinity));
  } else if (sortKey === 'name') {
    copy.sort((a, b) => a.display_name.localeCompare(b.display_name));
  } else if (sortKey === 'category') {
    copy.sort(
      (a, b) =>
        a.terrain_category.localeCompare(b.terrain_category) ||
        (a.distance_km ?? Infinity) - (b.distance_km ?? Infinity),
    );
  }
  return copy;
}

export function renderRoutingBanner(res: SearchResponse): {
  tone: 'neutral' | 'info' | 'warning' | 'error';
  html: string;
} {
  const r = res.routing;
  if (r.mode === 'offline_full_results') {
    const covBbox = r.coverage_bbox;
    const bboxNote = covBbox
      ? `Coverage envelope ${covBbox.min_lat.toFixed(2)}°N–${covBbox.max_lat.toFixed(2)}°N, ${covBbox.min_lon.toFixed(2)}°E–${covBbox.max_lon.toFixed(2)}°E.`
      : 'Regional offline index verified.';
    return {
      tone: 'neutral',
      html: `<strong>Regional Offline Index — Full Coverage:</strong> Answered locally from the indexed OpenStreetMap database in <span class="mono-value">${res.execution_time_ms.toFixed(1)} ms</span>. ${escapeHtml(bboxNote)}`,
    };
  }
  if (r.mode === 'offline_full_empty') {
    return {
      tone: 'warning',
      html: `<strong>Confirmed Inside Regional Coverage — 0 Tagged Matches:</strong> The search area is covered by the offline database, but no features matching the selected categories were found within <span class="mono-value">${res.radius_km.toFixed(1)} km</span>. Features may exist unmapped in OpenStreetMap.`,
    };
  }
  if (r.mode === 'offline_partial') {
    const pct =
      r.coverage_overlap_ratio != null
        ? `${Math.round((1 - r.coverage_overlap_ratio) * 100)}% outside regional bounds`
        : 'circle intersects boundary';
    return {
      tone: 'warning',
      html: `<strong>Partial Regional Coverage:</strong> Search area extends beyond the offline extract (${escapeHtml(pct)}). Peripheral features outside the extract perimeter are omitted.`,
    };
  }
  if (r.mode === 'live_fallback_index_unavailable') {
    return {
      tone: 'warning',
      html: `<strong>Local Index Unavailable — Routed to Live Search:</strong> ${escapeHtml(r.index_error ?? 'The local database could not be verified.')} Query executed safely against OpenStreetMap Overpass.`,
    };
  }
  if (r.mode === 'live_fallback_out_of_coverage') {
    return {
      tone: 'info',
      html: `<strong>Outside Regional Coverage — Routed to Live Overpass:</strong> Query coordinates fall outside the North India offline extract and were evaluated via live Overpass without failing silently.`,
    };
  }
  if (r.mode === 'live_error') {
    const outOfCoverage = r.fallback_reason === 'OUT_OF_COVERAGE' || r.coverage_status === 'OUT_OF_COVERAGE';
    const actionsHtml = buildErrorRecoveryActionsHtml({
      offlineReady: r.coverage_bbox !== null || r.offline_index_status === 'AVAILABLE',
      withinCoverage: outOfCoverage ? false : undefined,
      hybridAlreadyEnabled: r.hybrid_requested,
      useOfflineId: 'live-error-use-offline-btn',
      jumpOfflineId: 'live-error-jump-offline-btn',
      retryId: 'live-error-retry-btn',
      includeRetry: true,
    });
    return {
      tone: 'error',
      html: `<strong>Upstream Query Unavailable:</strong> ${escapeHtml(res.error_message ?? 'Live Overpass request failed.')}${actionsHtml}`,
    };
  }
  return {
    tone: 'neutral',
    html: `<strong>Standard Live Overpass Search:</strong> Experimental offline acceleration is disabled (production default). Query time <span class="mono-value">${res.execution_time_ms.toFixed(0)} ms</span>.`,
  };
}

function stripLeadingEmoji(label: string): string {
  return label.replace(/^[\p{Extended_Pictographic}\uFE0F\u200D\s]+/u, '').trim();
}

function renderTopographicSection(place: EnrichedPlace): string {
  const topo = place.topographic;
  if (!topo || !topo.should_render) return '';

  const cleanScale = topo.category_badge
    ? stripLeadingEmoji(topo.category_badge)
    : 'Mountain / Elevation Feature';

  const eleText = topo.elevation_display
    ? `<strong class="topo-ele-readout mono-value">${escapeHtml(topo.elevation_display)}</strong>`
    : '<span class="topo-ele-readout">Unspecified in OSM</span>';

  const metaParts: string[] = [`Provenance: ${topo.elevation_provenance}`];
  if (topo.local_rank_display) metaParts.push(topo.local_rank_display);
  if (topo.relative_relief_display) metaParts.push(topo.relative_relief_display);

  const cleanViewpoint = topo.viewpoint_badge
    ? stripLeadingEmoji(topo.viewpoint_badge)
    : '';

  const viewpointPart = cleanViewpoint
    ? `<div class="viewpoint-tag">
        <span class="viewpoint-tag-icon">${uiIconSvg('eye', 13, 'ui-icon')}</span>
        <span><strong>${escapeHtml(cleanViewpoint)}:</strong> <span class="viewpoint-tag-evidence">${escapeHtml(topo.viewpoint_evidence ?? 'Verified cue')}</span></span>
      </div>`
    : '';

  return `
    <div class="topo-panel" data-testid="topo-panel">
      <div class="topo-header">
        ${eleText}
        <span class="topo-scale-label">${escapeHtml(cleanScale)}</span>
      </div>
      <div class="topo-metrics-line">${escapeHtml(metaParts.join(' · '))}</div>
      ${viewpointPart}
      <div class="advisory-strip">
        <span class="advisory-icon">${uiIconSvg('triangleAlert', 13, 'ui-icon')}</span>
        <p class="safety-advisory" data-pretext>${escapeHtml(topo.safety_advisory)}</p>
      </div>
    </div>
  `;
}

function renderEvidenceDisclosure(place: EnrichedPlace, mode: 'closest' | 'recommended'): string {
  const ev = place.evidence;
  const rel = place.relevance;
  const tagChips = Object.entries(place.tags)
    .slice(0, 10)
    .map(([k, v]) => `<span class="tag-chip"><span class="tag-chip-key">${escapeHtml(k)}</span>=${escapeHtml(v)}</span>`)
    .join('');

  const relevanceBlock =
    rel && mode === 'recommended'
      ? `<div class="evidence-row">
          <span class="evidence-key">Recommended Score</span>
          <span class="evidence-val">
            <strong class="mono-value">${rel.composite_score.toFixed(3)}</strong>
            (Proximity <span class="mono-value">${rel.proximity_score.toFixed(2)}</span> ·
             Prominence <span class="mono-value">${rel.prominence_score.toFixed(2)}</span> ·
             Evidence <span class="mono-value">${rel.evidence_score.toFixed(2)}</span> ·
             Access <span class="mono-value">${rel.access_score.toFixed(2)}</span>)
          </span>
        </div>`
      : '';

  const eligibilityBlock = ev.eligibility
    ? `<div class="evidence-row">
        <span class="evidence-key">Eligibility Policy</span>
        <span class="evidence-val">
          <span class="mono-value">${escapeHtml(ev.eligibility.status)}</span> — ${escapeHtml(ev.eligibility.explanation)}
        </span>
      </div>`
    : '';

  return `
    <details class="evidence-disclosure">
      <summary>
        ${uiIconSvg('chevronDown', 14, 'disclosure-chevron')}
        <span>Inspect Evidence, Tags &amp; Access Provenance<span class="sr-only"> for ${escapeHtml(place.display_name)}</span></span>
      </summary>
      <div class="evidence-body">
        <div class="evidence-grid">
          <div class="evidence-row">
            <span class="evidence-key">Classification</span>
            <span class="evidence-val">
              <span class="mono-value">${escapeHtml(ev.classification.tier)}</span>
              (Rule <span class="mono-value">${escapeHtml(ev.classification.rule_id)}</span>)
              ${ev.classification.is_conflicted ? `<br/><strong>Conflict:</strong> ${escapeHtml(ev.classification.conflict_details ?? '')}` : ''}
            </span>
          </div>
          <div class="evidence-row">
            <span class="evidence-key">Spatial Precision</span>
            <span class="evidence-val">
              <span class="mono-value">${escapeHtml(ev.spatial.precision_tier)}</span> — ${escapeHtml(ev.spatial.disclaimer)}
            </span>
          </div>
          <div class="evidence-row">
            <span class="evidence-key">Access Evidence</span>
            <span class="evidence-val">${escapeHtml(ev.access.disclaimer || place.access_evidence || 'Unverified in OSM')}</span>
          </div>
          ${eligibilityBlock}
          ${relevanceBlock}
        </div>
        ${tagChips ? `<div class="tag-kv-list">${tagChips}</div>` : ''}
        <div class="external-links-row">
          <a class="external-link-pill" href="${escapeHtml(place.source_url)}" target="_blank" rel="noopener noreferrer">OpenStreetMap ${uiIconSvg('arrowUpRight', 13, 'ui-icon')}<span class="sr-only"> — ${escapeHtml(place.display_name)} (opens in new tab)</span></a>
          <a class="external-link-pill" href="${escapeHtml(place.google_maps_url)}" target="_blank" rel="noopener noreferrer">Google Maps ${uiIconSvg('arrowUpRight', 13, 'ui-icon')}<span class="sr-only"> — ${escapeHtml(place.display_name)} (opens in new tab)</span></a>
        </div>
      </div>
    </details>
  `;
}

function renderProbeSection(
  place: EnrichedPlace,
  probeState: GeometryResolutionResult | 'loading' | undefined,
): string {
  if (probeState === 'loading') {
    return `
      <div class="probe-row">
        <button type="button" class="btn-secondary" disabled>${uiIconSvg('crosshair', 14, 'ui-icon')} Checking Exact Geometry…</button>
      </div>
    `;
  }

  if (probeState && typeof probeState === 'object') {
    const outcomeLabels: Record<string, string> = {
      RESOLVED_INSIDE: 'Verified Inside Search Radius',
      RESOLVED_OUTSIDE: 'Verified Outside Search Radius',
      FAILED_INCONCLUSIVE: 'Probe Inconclusive',
      DECLINED_COMPLEXITY: 'Skipped (Geometry Too Complex)',
      CIRCUIT_OPEN: 'Probe Unavailable (Circuit Open)',
      UNRESOLVED: 'Boundary Unresolved',
      VERIFIED_INSIDE: 'Verified Inside Search Radius',
      VERIFIED_OUTSIDE: 'Verified Outside Search Radius',
      RATE_LIMITED: 'Probe Rate Limited',
    };
    const outcomeLabel = outcomeLabels[probeState.outcome] ?? probeState.outcome;
    const distNote =
      probeState.measured_min_distance_m != null
        ? ` (measured <span class="mono-value">${(probeState.measured_min_distance_m / 1000).toFixed(2)} km</span>)`
        : '';
    return `
      <div class="probe-result-box" data-probe-outcome="${escapeHtml(probeState.outcome)}">
        <strong>${escapeHtml(outcomeLabel)}${distNote}:</strong>
        <span>${escapeHtml(probeState.explanation)}</span>
      </div>
    `;
  }

  return `
    <div class="probe-row">
      <button
        type="button"
        class="btn-secondary"
        data-probe-place-id="${escapeHtml(place.id)}"
      >
        ${uiIconSvg('crosshair', 14, 'ui-icon')}
        Verify Exact Geometry
      </button>
      <span class="coord-caption">User-triggered single-element query (5s timeout, complexity-guarded)</span>
    </div>
  `;
}

export function renderPlacesListHtml(params: {
  places: readonly EnrichedPlace[];
  tab: LedgerTab;
  sortKey: PlaceSortKey;
  rankingMode: 'closest' | 'recommended';
  terrainMetaById: Map<string, TerrainCategoryMeta>;
  selectedPlaceId: string | null;
  probeStates: Map<string, GeometryResolutionResult | 'loading'>;
}): string {
  const ordered = sortPlaces(params.places, params.sortKey);

  if (ordered.length === 0) {
    if (params.tab === 'eligible') {
      return `
        <div class="empty-state-box">
          <h3>No matching natural features within radius</h3>
          <p>Expand the search radius or include additional terrain categories to broaden discovery.</p>
          <div class="error-recovery-actions">
            <button id="empty-expand-radius-btn" type="button" class="btn-primary error-action-btn">
              ${uiIconSvg('compass', 14, 'ui-icon')}
              <span>Expand radius to 25 km</span>
            </button>
            <button id="empty-reset-terrains-btn" type="button" class="btn-secondary error-action-btn">
              ${uiIconSvg('layers', 14, 'ui-icon')}
              <span>Include all terrain categories</span>
            </button>
          </div>
        </div>
      `;
    }
    return `
      <div class="empty-state-box">
        <h3>No candidates in this category</h3>
        <p>No places were assigned to this bucket during the last discovery run.</p>
      </div>
    `;
  }

  return ordered
    .map((place, index) => {
      const tMeta = params.terrainMetaById.get(place.terrain_category);
      const tLabel = tMeta?.display_name ?? place.terrain_category.replace(/_/g, ' ');
      const isHydro = tMeta?.is_hydro ?? false;
      const accessLabel = ACCESS_LABELS[place.access_status] ?? 'Access Unverified';
      const isSelected = place.id === params.selectedPlaceId;
      const enterAttr = index < 8 ? ` data-enter="${index}"` : '';
      const compactDistance =
        place.distance_km != null ? `${place.distance_km.toFixed(2)} km` : '';

      return `
        <article
          class="place-item"
          data-place-id="${escapeHtml(place.id)}"
          data-selected="${isSelected ? 'true' : 'false'}"${enterAttr}
        >
          <div class="place-row-layout">
            <span class="terrain-medallion" data-category="${escapeHtml(place.terrain_category)}" aria-hidden="true">
              ${terrainIconSvg(place.terrain_category, 18, 'medallion-svg')}
            </span>
            <div class="place-row-main">
              <div class="place-item-header">
                <h3 class="place-title">
                  <button
                    type="button"
                    class="place-select-btn"
                    data-select-place-id="${escapeHtml(place.id)}"
                    aria-pressed="${isSelected ? 'true' : 'false'}"
                  >${escapeHtml(place.display_name)}</button>
                </h3>
                ${compactDistance ? `<span class="distance-pill mono-value">${escapeHtml(compactDistance)}</span>` : ''}
              </div>
              <div class="place-meta-row">
                <span class="terrain-badge" data-hydro="${isHydro}">${escapeHtml(tLabel)}</span>
                <span class="access-badge" data-status="${escapeHtml(place.access_status)}">
                  ${accessIconSvg(place.access_status, 12)}
                  <span>${escapeHtml(accessLabel)}</span>
                </span>
                <span class="osm-id-label mono-value">${escapeHtml(place.id)}</span>
              </div>
              <div class="distance-line">
                <span class="mono-value">${escapeHtml(place.distance_display)}</span>
                <span class="coord-caption mono-value">${place.latitude.toFixed(4)}°N, ${place.longitude.toFixed(4)}°E</span>
              </div>
              ${params.tab === 'eligible' ? renderTopographicSection(place) : ''}
              ${params.tab === 'uncertain' ? renderProbeSection(place, params.probeStates.get(place.id)) : ''}
              ${renderEvidenceDisclosure(place, params.rankingMode)}
            </div>
          </div>
        </article>
      `;
    })
    .join('');
}

export function renderFunnelTabHtml(res: SearchResponse): string {
  const funnel = res.funnel;
  const t = res.telemetry ?? {};

  const stageLabels: Array<[string, string]> = [
    ['stage_1_raw_elements', 'Stage 1 — Raw Elements Retrieved'],
    ['stage_2_validated_elements', 'Stage 2 — Validated OSM Elements'],
    ['stage_3_normalized_places', 'Stage 3 — Normalized Place Entities'],
    ['stage_4_unique_primitives', 'Stage 4 — Primitive Deduplication'],
    ['stage_5_radius_retained', 'Stage 5 — Spatial Radius Filter'],
    ['stage_6_cache_retained', 'Stage 6 — Cache Scope Retained'],
    ['stage_7_eligible_candidates', 'Stage 7 — Eligibility & Safety Gate'],
    ['stage_8_primary_presented', 'Stage 8 — Primary Results Presented'],
    ['stage_9_diversity_deferred', 'Stage 9 — Deferred for Diversity'],
    ['stage_10_limit_truncated', 'Stage 10 — Truncated by Limit'],
  ];

  const rows = funnel
    ? stageLabels
        .map(
          ([key, label]) => `
        <div class="funnel-row">
          <span>${escapeHtml(label)}</span>
          <strong class="mono-value">${funnel.stage_counts[key] ?? 0}</strong>
        </div>
      `,
        )
        .join('')
    : '<p>Funnel accounting unavailable for this response.</p>';

  const rescueRow = funnel
    ? `
      <div class="funnel-row">
        <span>Extended Geometry Rescues (Bbox / Nearest Vertex)</span>
        <strong class="mono-value">${funnel.exclusions_and_rescues.extended_geometry_rescued ?? 0}</strong>
      </div>
      <div class="funnel-row">
        <span>Quarantined Ineligible (Hazards / Restricted / Utility)</span>
        <strong class="mono-value">${funnel.exclusions_and_rescues.ineligible_quarantined ?? 0}</strong>
      </div>
      <div class="funnel-row">
        <span>Conservation Check (Presented + Deferred + Truncated == Eligible)</span>
        <strong class="mono-value">${funnel.conservation_verified ? 'VERIFIED' : 'MISMATCH'}</strong>
      </div>
    `
    : '';

  const strategy = String(t.strategy ?? res.routing.backend_used);
  const cacheStatus = String(t.cache_status ?? (res.routing.is_offline ? 'LOCAL_INDEX' : 'NONE'));
  const cbState = String(t.circuit_breaker_state ?? 'CLOSED');
  const upstreamCalls = Number(t.upstream_requests ?? 0);

  return `
    <div class="funnel-view">
      <div class="funnel-section">
        <h3 class="control-section-title">Execution &amp; Backend Diagnostics</h3>
        <div class="funnel-row"><span>Backend Router Decision</span><strong class="mono-value">${escapeHtml(res.routing.backend_used)}</strong></div>
        <div class="funnel-row"><span>Execution Strategy</span><strong class="mono-value">${escapeHtml(strategy)}</strong></div>
        <div class="funnel-row"><span>Cache Outcome</span><strong class="mono-value">${escapeHtml(cacheStatus)}</strong></div>
        <div class="funnel-row"><span>Upstream HTTP Requests</span><strong class="mono-value">${upstreamCalls}</strong></div>
        <div class="funnel-row"><span>Circuit Breaker State</span><strong class="mono-value">${escapeHtml(cbState)}</strong></div>
      </div>
      <div class="funnel-section">
        <h3 class="control-section-title">10-Stage Candidate Completeness Funnel</h3>
        ${rows}
        ${rescueRow}
      </div>
    </div>
  `;
}
