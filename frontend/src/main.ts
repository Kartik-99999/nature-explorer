import '@fontsource/newsreader/400.css';
import '@fontsource/newsreader/400-italic.css';
import '@fontsource/newsreader/500.css';
import '@fontsource/newsreader/500-italic.css';
import '@fontsource/newsreader/600.css';
import '@fontsource/newsreader/700.css';
import '@fontsource/source-sans-3/400.css';
import '@fontsource/source-sans-3/500.css';
import '@fontsource/source-sans-3/600.css';
import '@fontsource/source-sans-3/700.css';
import '@fontsource/jetbrains-mono/400.css';
import '@fontsource/jetbrains-mono/500.css';
import '@fontsource/jetbrains-mono/600.css';
import 'leaflet/dist/leaflet.css';
import './styles/tokens.css';
import './styles/atlas.css';

import {
  ApiRequestError,
  fetchConfig,
  resolveUncertainGeometry,
  runNatureSearch,
} from './api';
import { renderElevationDock } from './elevationChart';
import { terrainIconSvg, uiIconSvg } from './icons';
import { AtlasMapController, type BasemapKind, type ViewportTelemetry } from './map';
import { PretextLayoutManager } from './pretextLayout';
import {
  escapeHtml,
  renderFunnelTabHtml,
  renderPlacesListHtml,
  renderRoutingBanner,
  renderSearchErrorPanelHtml,
} from './renderCards';
import type { CameraPreset, Terrain3DController, Terrain3DSceneParams } from './terrain3d';
import type {
  BoundingBox,
  ConfigResponse,
  GeometryResolutionResult,
  LedgerTab,
  PlaceSortKey,
  PresetLocation,
  SearchResponse,
  TerrainCategoryMeta,
} from './types';

interface AppState {
  config: ConfigResponse | null;
  terrainMetaById: Map<string, TerrainCategoryMeta>;
  presets: PresetLocation[];
  selectedTerrains: Set<string>;
  rankingMode: 'closest' | 'recommended';
  enableDiversity: boolean;
  enableHybridRouting: boolean;
  enableTopographicBadges: boolean;
  limit: number;
  activeTab: LedgerTab;
  sortKey: PlaceSortKey;
  selectedPlaceId: string | null;
  lastResult: SearchResponse | null;
  probeStates: Map<string, GeometryResolutionResult | 'loading'>;
  coverageBbox: BoundingBox | null;
  showCoverageOverlay: boolean;
  basemap: BasemapKind;
  viewportMode: '2d' | '3d';
  cameraPreset: CameraPreset;
  reliefExaggeration: number;
  theme: 'light' | 'night';
  isSearching: boolean;
}

const state: AppState = {
  config: null,
  terrainMetaById: new Map(),
  presets: [],
  selectedTerrains: new Set(['lakes', 'rivers', 'forests', 'hills_peaks']),
  rankingMode: 'closest',
  enableDiversity: false,
  enableHybridRouting: false,
  enableTopographicBadges: false,
  limit: 50,
  activeTab: 'eligible',
  sortKey: 'mode',
  selectedPlaceId: null,
  lastResult: null,
  probeStates: new Map(),
  coverageBbox: null,
  showCoverageOverlay: true,
  basemap: 'offline-grid',
  viewportMode: '2d',
  cameraPreset: 'overview',
  reliefExaggeration: 1.5,
  theme: 'light',
  isSearching: false,
};

let mapCtrl: AtlasMapController | null = null;
let terrain3d: Terrain3DController | null = null;
let terrain3dLoading: Promise<Terrain3DController | null> | null = null;
let pending3DScene: Terrain3DSceneParams | null = null;
const pretextMgr = new PretextLayoutManager();

async function ensureTerrain3D(): Promise<Terrain3DController | null> {
  if (terrain3d) return terrain3d;
  if (!terrain3dLoading) {
    terrain3dLoading = import('./terrain3d')
      .then(({ Terrain3DController: Ctor }) => {
        const ctrl = new Ctor(
          qs<HTMLElement>('#atlas-relief-3d'),
          (placeId) => {
            selectPlaceAcrossViews(placeId, false);
          },
          (preset) => {
            const normalized = preset === 'reset' ? 'overview' : preset;
            state.cameraPreset = normalized;
            document.querySelectorAll<HTMLButtonElement>('[data-camera-preset]').forEach((b) => {
              b.setAttribute(
                'aria-pressed',
                b.getAttribute('data-camera-preset') === normalized ? 'true' : 'false',
              );
            });
            announce3DStatus(`3D camera switched to ${normalized} view.`);
          },
        );
        terrain3d = ctrl;
        if (pending3DScene) {
          ctrl.renderSearchScene(pending3DScene);
        }
        return ctrl;
      })
      .catch(() => null);
  }
  return terrain3dLoading;
}

function prefersReducedMotion(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

function qs<T extends HTMLElement>(selector: string): T {
  const el = document.querySelector<T>(selector);
  if (!el) throw new Error(`Missing required element: ${selector}`);
  return el;
}

function populatePresets(presets: PresetLocation[]): void {
  const select = qs<HTMLSelectElement>('#preset-select');
  const opts = [
    `<option value="">Custom Location</option>`,
    ...presets.map(
      (p) => `<option value="${escapeHtml(p.query)}">${escapeHtml(p.label)}</option>`,
    ),
  ];
  select.innerHTML = opts.join('');
}

function renderTerrainFilterChips(terrains: TerrainCategoryMeta[]): void {
  const container = qs<HTMLElement>('#terrain-chips');
  container.innerHTML = terrains
    .map((t) => {
      const pressed = state.selectedTerrains.has(t.id);
      return `
        <button
          type="button"
          class="terrain-chip"
          data-terrain-id="${escapeHtml(t.id)}"
          aria-pressed="${pressed ? 'true' : 'false'}"
          title="${escapeHtml(t.description)}"
        >
          ${terrainIconSvg(t.id, 14, 'chip-icon')}
          <span>${escapeHtml(t.display_name)}</span>
        </button>
      `;
    })
    .join('');

  container.querySelectorAll<HTMLButtonElement>('[data-terrain-id]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const tid = btn.getAttribute('data-terrain-id');
      if (!tid) return;
      if (state.selectedTerrains.has(tid)) {
        if (state.selectedTerrains.size > 1) {
          state.selectedTerrains.delete(tid);
        }
      } else {
        state.selectedTerrains.add(tid);
      }
      renderTerrainFilterChips(terrains);
      syncFilterIndicator();
    });
  });
}

function syncFilterIndicator(): void {
  const btn = document.querySelector<HTMLButtonElement>('#toggle-controls-btn');
  if (!btn) return;
  const activeFlags =
    (state.enableHybridRouting ? 1 : 0) +
    (state.enableTopographicBadges ? 1 : 0) +
    (state.enableDiversity ? 1 : 0) +
    (state.rankingMode !== 'closest' ? 1 : 0);
  btn.setAttribute('data-has-overrides', activeFlags > 0 ? 'true' : 'false');
  const badge = document.querySelector<HTMLElement>('#controls-override-badge');
  if (badge) {
    badge.hidden = activeFlags === 0;
    badge.textContent = String(activeFlags);
  }
  btn.setAttribute(
    'aria-label',
    activeFlags > 0 ? `Filters (${activeFlags} active)` : 'Filters',
  );
}

function announce3DStatus(message: string): void {
  const live = document.querySelector<HTMLElement>('#relief-3d-status');
  if (live) {
    live.textContent = message;
  }
}

function setViewportMode(mode: '2d' | '3d'): void {
  state.viewportMode = mode;
  const is3D = mode === '3d';

  const shell = document.querySelector<HTMLElement>('.atlas-shell');
  const host = document.querySelector<HTMLElement>('.map-canvas-host');
  const mapEl = document.querySelector<HTMLElement>('#atlas-map');
  const reliefEl = document.querySelector<HTMLElement>('#atlas-relief-3d');
  const basemaps2d = document.querySelector<HTMLElement>('#hud-2d-basemaps');
  const cameraStrip = document.querySelector<HTMLElement>('#hud-camera-strip');

  shell?.setAttribute('data-viewport-mode', mode);
  host?.setAttribute('data-viewport-mode', mode);

  document.querySelectorAll<HTMLButtonElement>('[data-viewport-mode]').forEach((btn) => {
    btn.setAttribute('aria-pressed', btn.getAttribute('data-viewport-mode') === mode ? 'true' : 'false');
  });

  if (mapEl) mapEl.hidden = is3D;
  if (reliefEl) reliefEl.hidden = !is3D;
  if (basemaps2d) basemaps2d.hidden = is3D;
  if (cameraStrip) cameraStrip.hidden = !is3D;

  if (is3D) {
    announce3DStatus('Loading 3D topographic relief stage…');
    void ensureTerrain3D().then((ctrl) => {
      if (!ctrl || state.viewportMode !== '3d') return;
      ctrl.setCoverageVisible(state.showCoverageOverlay);
      ctrl.setReliefExaggeration(state.reliefExaggeration);
      ctrl.setCameraPreset(state.cameraPreset);
      ctrl.setActive(true);
      ctrl.refreshTheme();
      if (state.selectedPlaceId) {
        ctrl.selectPlace(state.selectedPlaceId, false);
      }
      const diag = ctrl.getDiagnostics();
      announce3DStatus(
        diag.webglSupported
          ? `3D topographic relief active showing ${diag.placeCount} places and ${diag.peakCount} summit features.`
          : '3D WebGL stage unavailable; fallback notice displayed.',
      );
    });
  } else {
    terrain3d?.setActive(false);
    mapCtrl?.invalidateSize(false);
    announce3DStatus('2D cartographic atlas map active.');
  }
}

function updateBackendPill(res: SearchResponse): void {
  const pill = qs<HTMLElement>('#backend-status-pill');
  pill.setAttribute('data-routing-mode', res.routing.mode);
  const labelMap: Record<string, string> = {
    offline_full_results: `Offline SQLite · ${res.execution_time_ms.toFixed(0)} ms`,
    offline_full_empty: 'Offline · 0 matches',
    offline_partial: 'Offline · Partial',
    live_fallback_out_of_coverage: 'Live Fallback',
    live_fallback_index_unavailable: 'Live Fallback',
    live_error: 'Service Error',
    live_default: `Live Overpass · ${res.execution_time_ms.toFixed(0)} ms`,
  };
  const labelText = labelMap[res.routing.mode] ?? res.routing.headline;
  const textSpan = pill.querySelector<HTMLElement>('.pill-text');
  if (textSpan) {
    textSpan.textContent = labelText;
  } else {
    pill.textContent = labelText;
  }
}

function setDossierCollapsed(collapsed: boolean, manageFocus = false): void {
  const shell = document.querySelector<HTMLElement>('.atlas-shell');
  const ledger = document.querySelector<HTMLElement>('.ledger-pane');
  const reopenBtn = document.querySelector<HTMLButtonElement>('#reopen-dossier-btn');
  const reopenLabel = document.querySelector<HTMLElement>('#reopen-dossier-label');
  if (shell) {
    shell.setAttribute('data-dossier-collapsed', collapsed ? 'true' : 'false');
  }
  if (ledger) {
    ledger.setAttribute('aria-hidden', collapsed ? 'true' : 'false');
    (ledger as HTMLElement & { inert?: boolean }).inert = collapsed;
  }
  if (reopenBtn) {
    reopenBtn.hidden = !collapsed;
  }
  if (reopenLabel) {
    const count = state.lastResult?.returned_count;
    reopenLabel.textContent = count != null ? `Show Dossier · ${count}` : 'Show Dossier';
  }
  if (manageFocus) {
    if (collapsed) {
      reopenBtn?.focus();
    } else {
      document.querySelector<HTMLButtonElement>('#collapse-dossier-btn')?.focus();
    }
  }
  mapCtrl?.invalidateSize(false);
}

function bindCollapseDossierButton(): void {
  const btn = document.querySelector<HTMLButtonElement>('#collapse-dossier-btn');
  if (!btn) return;
  btn.addEventListener('click', () => {
    setDossierCollapsed(true, true);
  });
}

function updateMapTelemetry(telemetry: ViewportTelemetry): void {
  const readout = document.querySelector<HTMLElement>('#map-telemetry-readout');
  if (!readout) return;
  const latStr = `${Math.abs(telemetry.latitude).toFixed(4)}°${telemetry.latitude >= 0 ? 'N' : 'S'}`;
  const lonStr = `${Math.abs(telemetry.longitude).toFixed(4)}°${telemetry.longitude >= 0 ? 'E' : 'W'}`;
  readout.textContent = `${latStr} · ${lonStr} · Z${telemetry.zoom}`;
}

function selectPlaceAcrossViews(placeId: string, panMap = true): void {
  state.selectedPlaceId = placeId;
  const scrollBehavior: ScrollBehavior = prefersReducedMotion() ? 'auto' : 'smooth';
  document.querySelectorAll<HTMLElement>('[data-place-id]').forEach((el) => {
    const matched = el.getAttribute('data-place-id') === placeId;
    el.setAttribute('data-selected', matched ? 'true' : 'false');
    const selectBtn = el.querySelector<HTMLButtonElement>('[data-select-place-id]');
    if (selectBtn) {
      selectBtn.setAttribute('aria-pressed', matched ? 'true' : 'false');
    }
    if (matched && !panMap) {
      el.scrollIntoView({ behavior: scrollBehavior, block: 'nearest' });
    }
  });
  mapCtrl?.selectPlace(placeId, panMap);
  terrain3d?.selectPlace(placeId, panMap);
  if (state.lastResult) {
    renderElevationDock(
      qs<HTMLElement>('#elevation-dock'),
      state.lastResult.topography_summary,
      state.selectedPlaceId,
      (pid) => selectPlaceAcrossViews(pid, true),
    );
  }
}

async function handleGeometryProbe(placeId: string): Promise<void> {
  const res = state.lastResult;
  if (!res) return;
  const target = res.uncertain_places.find((p) => p.id === placeId);
  if (!target) return;

  state.probeStates.set(placeId, 'loading');
  renderActiveLedger();

  try {
    const probeRes = await resolveUncertainGeometry({
      osm_type: target.osm_type,
      osm_id: target.osm_id,
      query_lat: res.query_center.latitude,
      query_lon: res.query_center.longitude,
      radius_km: res.radius_km,
      bounds: target.bounds,
    });
    state.probeStates.set(placeId, probeRes);
  } catch (err) {
    state.probeStates.set(placeId, {
      osm_type: target.osm_type,
      osm_id: target.osm_id,
      outcome: 'FAILED_INCONCLUSIVE',
      measured_min_distance_m: null,
      query_radius_m: res.radius_km * 1000,
      is_verified_inside: false,
      explanation: err instanceof Error ? err.message : 'Unable to probe element geometry',
      coordinates_count: 0,
      timestamp: new Date().toISOString(),
      cache_hit: false,
      error: 'REQUEST_ERROR',
    });
  }
  renderActiveLedger();
}

function renderActiveLedger(): void {
  const res = state.lastResult;
  const scrollHost = qs<HTMLElement>('#ledger-scroll');

  if (!res) return;

  const counts: Record<LedgerTab, number> = {
    eligible: res.places.length,
    deferred: res.deferred_places.length,
    quarantined: res.ineligible_places.length,
    uncertain: res.uncertain_places.length,
    funnel: res.funnel ? 10 : 0,
  };

  document.querySelectorAll<HTMLButtonElement>('[data-tab]').forEach((tabBtn) => {
    const tabKey = tabBtn.getAttribute('data-tab') as LedgerTab;
    tabBtn.setAttribute('aria-selected', tabKey === state.activeTab ? 'true' : 'false');
    const countBadge = tabBtn.querySelector<HTMLElement>('.tab-count');
    if (countBadge && tabKey !== 'funnel') {
      countBadge.textContent = String(counts[tabKey] ?? 0);
    }
  });

  const sortBar = qs<HTMLElement>('#ledger-sort-bar');
  sortBar.hidden = state.activeTab === 'funnel';

  if (state.activeTab === 'funnel') {
    scrollHost.innerHTML = renderFunnelTabHtml(res);
    return;
  }

  const bucketMap: Record<Exclude<LedgerTab, 'funnel'>, typeof res.places> = {
    eligible: res.places,
    deferred: res.deferred_places,
    quarantined: res.ineligible_places,
    uncertain: res.uncertain_places,
  };

  scrollHost.innerHTML = renderPlacesListHtml({
    places: bucketMap[state.activeTab],
    tab: state.activeTab,
    sortKey: state.sortKey,
    rankingMode: res.ranking_mode,
    terrainMetaById: state.terrainMetaById,
    selectedPlaceId: state.selectedPlaceId,
    probeStates: state.probeStates,
  });

  scrollHost.querySelectorAll<HTMLElement>('[data-place-id]').forEach((card) => {
    card.addEventListener('click', (evt) => {
      const targetEl = evt.target as HTMLElement;
      if (targetEl.closest('a, summary, button')) return;
      const pid = card.getAttribute('data-place-id');
      if (pid) selectPlaceAcrossViews(pid, true);
    });
  });

  scrollHost.querySelectorAll<HTMLButtonElement>('[data-select-place-id]').forEach((btn) => {
    btn.addEventListener('click', (evt) => {
      evt.stopPropagation();
      const pid = btn.getAttribute('data-select-place-id');
      if (pid) selectPlaceAcrossViews(pid, true);
    });
  });

  scrollHost.querySelectorAll<HTMLButtonElement>('[data-probe-place-id]').forEach((btn) => {
    btn.addEventListener('click', (evt) => {
      evt.stopPropagation();
      const pid = btn.getAttribute('data-probe-place-id');
      if (pid) void handleGeometryProbe(pid);
    });
  });

  scrollHost.querySelector<HTMLButtonElement>('#empty-expand-radius-btn')?.addEventListener('click', () => {
    const radiusSelect = document.querySelector<HTMLSelectElement>('#radius-select');
    if (radiusSelect && Array.from(radiusSelect.options).some((opt) => opt.value === '25')) {
      radiusSelect.value = '25';
    }
    void executeDiscovery();
  });

  scrollHost.querySelector<HTMLButtonElement>('#empty-reset-terrains-btn')?.addEventListener('click', () => {
    if (state.config?.terrains) {
      state.selectedTerrains = new Set(state.config.terrains.map((t) => t.id));
      renderTerrainFilterChips(state.config.terrains);
      syncFilterIndicator();
    }
    void executeDiscovery();
  });

  pretextMgr.refreshTargets(scrollHost);
}

function wireRecoveryButtons(scope: HTMLElement): void {
  scope
    .querySelectorAll<HTMLButtonElement>('#error-use-offline-btn, #live-error-use-offline-btn')
    .forEach((btn) => {
      btn.addEventListener('click', () => {
        const hybridBox = document.querySelector<HTMLInputElement>('#flag-hybrid');
        if (hybridBox) hybridBox.checked = true;
        state.enableHybridRouting = true;
        syncFilterIndicator();
        void executeDiscovery();
      });
    });

  scope
    .querySelectorAll<HTMLButtonElement>('#error-jump-offline-btn, #live-error-jump-offline-btn')
    .forEach((btn) => {
      btn.addEventListener('click', () => {
        const targetCoords = btn.getAttribute('data-jump-coords') ?? '30.7425, 76.8183';
        const targetRadius = btn.getAttribute('data-jump-radius') ?? '10';
        const locInput = document.querySelector<HTMLInputElement>('#location-input');
        const presetSelect = document.querySelector<HTMLSelectElement>('#preset-select');
        const radiusSelect = document.querySelector<HTMLSelectElement>('#radius-select');
        const hybridBox = document.querySelector<HTMLInputElement>('#flag-hybrid');

        if (locInput) locInput.value = targetCoords;
        if (presetSelect) {
          presetSelect.value = Array.from(presetSelect.options).some(
            (opt) => opt.value === targetCoords,
          )
            ? targetCoords
            : '';
        }
        if (
          radiusSelect &&
          Array.from(radiusSelect.options).some((opt) => opt.value === targetRadius)
        ) {
          radiusSelect.value = targetRadius;
        }
        if (hybridBox) hybridBox.checked = true;
        state.enableHybridRouting = true;
        syncFilterIndicator();
        void executeDiscovery();
      });
    });

  scope
    .querySelectorAll<HTMLButtonElement>('#error-retry-live-btn, #live-error-retry-btn')
    .forEach((btn) => {
      btn.addEventListener('click', () => {
        void executeDiscovery();
      });
    });
}

function renderSearchResult(res: SearchResponse): void {
  state.lastResult = res;
  state.selectedPlaceId = null;
  state.probeStates.clear();
  setDossierCollapsed(false);

  updateBackendPill(res);

  const summaryEl = qs<HTMLElement>('#ledger-summary');
  const routingBanner = renderRoutingBanner(res);
  summaryEl.innerHTML = `
    <div class="dossier-masthead-row">
      <div class="dossier-title-wrap">
        <h2 class="summary-headline">${escapeHtml(res.resolved_label)}</h2>
        <div class="summary-stats">
          <span class="summary-stat-pill"><strong class="mono-value">${res.returned_count}</strong> shown</span>
          <span class="summary-stat-pill"><strong class="mono-value">${res.radius_km.toFixed(1)} km</strong> radius</span>
          <span class="summary-stat-pill"><strong class="mono-value">${res.execution_time_ms.toFixed(0)} ms</strong></span>
        </div>
      </div>
      <button
        id="collapse-dossier-btn"
        type="button"
        class="dossier-collapse-btn"
        title="Hide dossier to inspect panoramic relief map"
        aria-label="Hide dossier panel"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="m15 18-6-6 6-6" />
        </svg>
      </button>
    </div>
    <div class="routing-notice" data-tone="${routingBanner.tone}" role="status">
      ${routingBanner.html}
    </div>
  `;
  bindCollapseDossierButton();
  wireRecoveryButtons(summaryEl);

  renderActiveLedger();

  const scenePayload = {
    centerLat: res.query_center.latitude,
    centerLon: res.query_center.longitude,
    centerLabel: res.resolved_label,
    radiusKm: res.radius_km,
    places: res.places,
    coverageBbox: res.routing.coverage_bbox ?? state.coverageBbox,
  };
  pending3DScene = scenePayload;
  mapCtrl?.renderSearchScene(scenePayload);
  terrain3d?.renderSearchScene(scenePayload);

  renderElevationDock(
    qs<HTMLElement>('#elevation-dock'),
    res.topography_summary,
    state.selectedPlaceId,
    (pid) => selectPlaceAcrossViews(pid, true),
  );
}

function renderSearchError(err: unknown): void {
  setDossierCollapsed(false);
  const summaryEl = qs<HTMLElement>('#ledger-summary');
  const apiErr = err instanceof ApiRequestError ? err : null;
  const message =
    err instanceof Error ? err.message : 'Unable to execute terrain search.';

  const pill = document.querySelector<HTMLElement>('#backend-status-pill');
  if (pill) {
    pill.setAttribute('data-routing-mode', 'live_error');
    const textSpan = pill.querySelector<HTMLElement>('.pill-text');
    const pillLabel =
      apiErr?.code === 'CIRCUIT_BREAKER_OPEN'
        ? 'Overpass Paused (503)'
        : 'Upstream Error';
    if (textSpan) textSpan.textContent = pillLabel;
    else pill.textContent = pillLabel;
  }

  summaryEl.innerHTML = renderSearchErrorPanelHtml({
    message,
    code: apiErr?.code,
    status: apiErr?.status,
    details: apiErr?.details,
    offlineAvailable: state.config?.offline_coverage.available ?? false,
    hybridAlreadyEnabled: apiErr?.details?.hybrid_routing ?? state.enableHybridRouting,
  });

  wireRecoveryButtons(summaryEl);
}

function setSubmitLoading(isLoading: boolean): void {
  state.isSearching = isLoading;
  const submitBtn = qs<HTMLButtonElement>('#search-submit-btn');
  submitBtn.disabled = isLoading;
  submitBtn.setAttribute('data-loading', isLoading ? 'true' : 'false');
  if (isLoading) {
    submitBtn.setAttribute('aria-busy', 'true');
  } else {
    submitBtn.removeAttribute('aria-busy');
  }
  const label = submitBtn.querySelector<HTMLElement>('.btn-label');
  if (label) {
    label.textContent = isLoading ? 'Exploring…' : 'Explore Terrain';
  } else {
    submitBtn.textContent = isLoading ? 'Exploring…' : 'Explore Terrain';
  }

  document.querySelectorAll<HTMLButtonElement>('[data-quick-launch], [data-error-action]').forEach((btn) => {
    btn.disabled = isLoading;
  });
}

function setControlsDrawerOpen(isOpen: boolean, restoreFocus = false): void {
  const drawerBtn = document.querySelector<HTMLButtonElement>('#toggle-controls-btn');
  const drawer = document.querySelector<HTMLElement>('#controls-drawer');
  const wasInDrawer = Boolean(
    drawer && document.activeElement && drawer.contains(document.activeElement),
  );
  if (drawerBtn) {
    drawerBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
  }
  if (drawer) {
    drawer.hidden = !isOpen;
    if (isOpen) {
      drawer.querySelector<HTMLElement>('button, input, select')?.focus();
    } else if (restoreFocus && wasInDrawer) {
      drawerBtn?.focus();
    }
  }
}

async function executeDiscovery(): Promise<void> {
  if (state.isSearching) return;
  setControlsDrawerOpen(false);
  const locationInput = qs<HTMLInputElement>('#location-input').value.trim();
  const radiusKm = Number(qs<HTMLSelectElement>('#radius-select').value);

  if (!locationInput) {
    renderSearchError(new ApiRequestError('Enter a place name or decimal coordinates such as "30.7425, 76.8183".', 'MISSING_LOCATION', 422));
    return;
  }

  setSubmitLoading(true);

  try {
    const result = await runNatureSearch({
      location: locationInput,
      radius_km: radiusKm,
      terrain_types: Array.from(state.selectedTerrains),
      limit: state.limit,
      ranking_mode: state.rankingMode,
      enable_presentation_diversity: state.enableDiversity,
      enable_hybrid_routing: state.enableHybridRouting,
      enable_topographic_badges: state.enableTopographicBadges,
    });
    setSubmitLoading(false);
    renderSearchResult(result);
  } catch (err) {
    setSubmitLoading(false);
    renderSearchError(err);
  }
}

function wireControls(): void {
  const form = qs<HTMLFormElement>('#search-form');
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    void executeDiscovery();
  });

  const presetSelect = qs<HTMLSelectElement>('#preset-select');
  const locInput = qs<HTMLInputElement>('#location-input');
  const radiusSelect = qs<HTMLSelectElement>('#radius-select');
  presetSelect.addEventListener('change', () => {
    if (presetSelect.value) {
      locInput.value = presetSelect.value;
    }
  });
  locInput.addEventListener('input', () => {
    const cur = locInput.value.trim();
    presetSelect.value = Array.from(presetSelect.options).some((opt) => opt.value === cur)
      ? cur
      : '';
  });

  // Initial welcome screen quick-launch expedition dispatches
  document.querySelectorAll<HTMLButtonElement>('[data-quick-launch]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const coords = btn.getAttribute('data-quick-launch');
      const quickRadius = btn.getAttribute('data-quick-radius');
      if (!coords) return;
      locInput.value = coords;
      if (Array.from(presetSelect.options).some((opt) => opt.value === coords)) {
        presetSelect.value = coords;
      } else {
        presetSelect.value = '';
      }
      if (quickRadius && Array.from(radiusSelect.options).some((opt) => opt.value === quickRadius)) {
        radiusSelect.value = quickRadius;
      }
      void executeDiscovery();
    });
  });

  // Controls drawer toggle & Escape / outside-click dismissal
  const drawerBtn = qs<HTMLButtonElement>('#toggle-controls-btn');
  const headerEl = qs<HTMLElement>('.command-header');
  drawerBtn.addEventListener('click', () => {
    const isExpanded = drawerBtn.getAttribute('aria-expanded') === 'true';
    setControlsDrawerOpen(!isExpanded);
  });

  document.addEventListener('keydown', (evt) => {
    if (evt.key === 'Escape' && drawerBtn.getAttribute('aria-expanded') === 'true') {
      setControlsDrawerOpen(false, true);
    }
  });

  document.addEventListener('click', (evt) => {
    if (
      drawerBtn.getAttribute('aria-expanded') === 'true' &&
      !headerEl.contains(evt.target as Node)
    ) {
      setControlsDrawerOpen(false);
    }
  });

  // Dynamically align floating dock offsets below wrapped header bars (961-1180px)
  if (typeof ResizeObserver !== 'undefined') {
    const syncDockOffset = (): void => {
      const rect = headerEl.getBoundingClientRect();
      const offsetPx = Math.max(76, Math.round(rect.bottom + 12));
      document.documentElement.style.setProperty('--command-dock-offset', `${offsetPx}px`);
    };
    new ResizeObserver(syncDockOffset).observe(headerEl);
    syncDockOffset();
  }

  // Ranking mode segmented controls
  document.querySelectorAll<HTMLButtonElement>('[data-ranking-mode]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.getAttribute('data-ranking-mode') as 'closest' | 'recommended';
      state.rankingMode = mode;
      document.querySelectorAll<HTMLButtonElement>('[data-ranking-mode]').forEach((b) => {
        b.setAttribute('aria-pressed', b.getAttribute('data-ranking-mode') === mode ? 'true' : 'false');
      });
      syncFilterIndicator();
    });
  });

  // Experimental & diversity checkboxes
  const divBox = qs<HTMLInputElement>('#flag-diversity');
  divBox.addEventListener('change', () => {
    state.enableDiversity = divBox.checked;
    syncFilterIndicator();
  });

  const hybridBox = qs<HTMLInputElement>('#flag-hybrid');
  hybridBox.addEventListener('change', () => {
    state.enableHybridRouting = hybridBox.checked;
    syncFilterIndicator();
  });

  const topoBox = qs<HTMLInputElement>('#flag-topography');
  topoBox.addEventListener('change', () => {
    state.enableTopographicBadges = topoBox.checked;
    syncFilterIndicator();
  });

  const limitSelect = qs<HTMLSelectElement>('#limit-select');
  limitSelect.addEventListener('change', () => {
    state.limit = Number(limitSelect.value);
  });

  // Ledger tabs
  document.querySelectorAll<HTMLButtonElement>('[data-tab]').forEach((tabBtn) => {
    tabBtn.addEventListener('click', () => {
      state.activeTab = tabBtn.getAttribute('data-tab') as LedgerTab;
      renderActiveLedger();
    });
  });

  // Sort select
  const sortSelect = qs<HTMLSelectElement>('#sort-select');
  sortSelect.addEventListener('change', () => {
    state.sortKey = sortSelect.value as PlaceSortKey;
    renderActiveLedger();
  });

  // Basemap selector
  document.querySelectorAll<HTMLButtonElement>('[data-basemap]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const kind = btn.getAttribute('data-basemap') as BasemapKind;
      state.basemap = kind;
      document.querySelectorAll<HTMLButtonElement>('[data-basemap]').forEach((b) => {
        b.setAttribute('aria-pressed', b.getAttribute('data-basemap') === kind ? 'true' : 'false');
      });
      mapCtrl?.setBasemap(kind);
    });
  });

  // Viewport 2D / 3D toggle
  document.querySelectorAll<HTMLButtonElement>('[data-viewport-mode]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.getAttribute('data-viewport-mode') === '3d' ? '3d' : '2d';
      setViewportMode(mode);
    });
  });

  // 3D Camera presets, relief exaggeration, reset, and single-pointer fallbacks
  document.querySelectorAll<HTMLButtonElement>('[data-camera-preset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const preset = (btn.getAttribute('data-camera-preset') ?? 'overview') as CameraPreset;
      state.cameraPreset = preset;
      document.querySelectorAll<HTMLButtonElement>('[data-camera-preset]').forEach((b) => {
        b.setAttribute('aria-pressed', b.getAttribute('data-camera-preset') === preset ? 'true' : 'false');
      });
      terrain3d?.setCameraPreset(preset);
      announce3DStatus(`3D camera switched to ${preset} view.`);
    });
  });

  document.querySelectorAll<HTMLButtonElement>('[data-relief-exag]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const scale = Number(btn.getAttribute('data-relief-exag') ?? '1.5');
      state.reliefExaggeration = scale;
      document.querySelectorAll<HTMLButtonElement>('[data-relief-exag]').forEach((b) => {
        b.setAttribute('aria-pressed', Number(b.getAttribute('data-relief-exag')) === scale ? 'true' : 'false');
      });
      terrain3d?.setReliefExaggeration(scale);
      announce3DStatus(`Relief exaggeration set to ${scale}x.`);
    });
  });

  document.querySelector<HTMLButtonElement>('#camera-reset-btn')?.addEventListener('click', () => {
    state.cameraPreset = 'overview';
    document.querySelectorAll<HTMLButtonElement>('[data-camera-preset]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-camera-preset') === 'overview' ? 'true' : 'false');
    });
    terrain3d?.setCameraPreset('reset');
    announce3DStatus('3D camera reset to overview.');
  });

  document.querySelector<HTMLButtonElement>('#relief-zoom-in-btn')?.addEventListener('click', () => {
    terrain3d?.zoomStep(0.8);
  });
  document.querySelector<HTMLButtonElement>('#relief-zoom-out-btn')?.addEventListener('click', () => {
    terrain3d?.zoomStep(1.25);
  });
  document.querySelector<HTMLButtonElement>('#relief-rotate-left-btn')?.addEventListener('click', () => {
    terrain3d?.orbitStep(Math.PI / 6, 0);
  });
  document.querySelector<HTMLButtonElement>('#relief-rotate-right-btn')?.addEventListener('click', () => {
    terrain3d?.orbitStep(-Math.PI / 6, 0);
  });

  // Coverage envelope toggle
  const covBtn = qs<HTMLButtonElement>('#toggle-coverage-btn');
  covBtn.addEventListener('click', () => {
    state.showCoverageOverlay = !state.showCoverageOverlay;
    covBtn.setAttribute('aria-pressed', state.showCoverageOverlay ? 'true' : 'false');
    mapCtrl?.setCoverageOverlay(state.coverageBbox, state.showCoverageOverlay);
    terrain3d?.setCoverageVisible(state.showCoverageOverlay);
  });

  // Day / Night theme toggle (suppress per-component background transitions so all panes switch atomically)
  const themeBtn = qs<HTMLButtonElement>('#toggle-theme-btn');
  themeBtn.addEventListener('click', () => {
    document.documentElement.classList.add('theme-switching');
    state.theme = state.theme === 'light' ? 'night' : 'light';
    const iconSpan = themeBtn.querySelector<HTMLElement>('.btn-icon');
    const labelSpan = themeBtn.querySelector<HTMLElement>('.btn-label');

    if (state.theme === 'night') {
      document.documentElement.setAttribute('data-theme', 'night');
      themeBtn.setAttribute('aria-pressed', 'true');
      if (iconSpan) iconSpan.innerHTML = uiIconSvg('sun', 15, 'ui-icon');
      if (labelSpan) labelSpan.textContent = 'Day Paper';
    } else {
      document.documentElement.removeAttribute('data-theme');
      themeBtn.setAttribute('aria-pressed', 'false');
      if (iconSpan) iconSpan.innerHTML = uiIconSvg('moon', 15, 'ui-icon');
      if (labelSpan) labelSpan.textContent = 'Night Slate';
    }
    mapCtrl?.refreshTheme();
    terrain3d?.refreshTheme();
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        document.documentElement.classList.remove('theme-switching');
      });
    });
  });

  bindCollapseDossierButton();
  document.querySelector<HTMLButtonElement>('#reopen-dossier-btn')?.addEventListener('click', () => {
    setDossierCollapsed(false, true);
  });

  // Mobile List/Map view toggle
  const shell = qs<HTMLElement>('.atlas-shell');
  document.querySelectorAll<HTMLButtonElement>('[data-mobile-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const view = btn.getAttribute('data-mobile-tab') ?? 'list';
      shell.setAttribute('data-mobile-view', view);
      document.querySelectorAll<HTMLButtonElement>('[data-mobile-tab]').forEach((b) => {
        b.setAttribute('aria-pressed', b.getAttribute('data-mobile-tab') === view ? 'true' : 'false');
      });
      if (view === 'map') {
        if (state.viewportMode === '3d') {
          terrain3d?.setActive(true);
        } else {
          mapCtrl?.invalidateSize(true);
        }
      }
    });
  });
}

async function bootstrap(): Promise<void> {
  await pretextMgr.init();
  mapCtrl = new AtlasMapController(
    'atlas-map',
    (placeId) => {
      selectPlaceAcrossViews(placeId, false);
    },
    updateMapTelemetry,
  );
  wireControls();

  try {
    const cfg = await fetchConfig();
    state.config = cfg;
    state.presets = cfg.presets;
    state.rankingMode = cfg.defaults.default_ranking_mode;
    state.enableDiversity = cfg.defaults.enable_presentation_diversity;
    state.enableHybridRouting = cfg.defaults.enable_hybrid_routing;
    state.enableTopographicBadges = cfg.defaults.enable_topographic_badges;
    state.coverageBbox = cfg.offline_coverage.coverage_bbox;
    state.selectedTerrains = new Set(cfg.default_terrains);

    for (const t of cfg.terrains) {
      state.terrainMetaById.set(t.id, t);
    }

    populatePresets(cfg.presets);
    renderTerrainFilterChips(cfg.terrains);

    const locInput = qs<HTMLInputElement>('#location-input');
    const presetSelect = qs<HTMLSelectElement>('#preset-select');
    const initialVal = locInput.value.trim();
    if (Array.from(presetSelect.options).some((opt) => opt.value === initialVal)) {
      presetSelect.value = initialVal;
    }

    // Sync checkboxes strictly to backend conservative defaults (all OFF by default)
    qs<HTMLInputElement>('#flag-diversity').checked = state.enableDiversity;
    qs<HTMLInputElement>('#flag-hybrid').checked = state.enableHybridRouting;
    qs<HTMLInputElement>('#flag-topography').checked = state.enableTopographicBadges;
    syncFilterIndicator();

    mapCtrl.setCoverageOverlay(state.coverageBbox, state.showCoverageOverlay);
    pending3DScene = {
      centerLat: 30.7425,
      centerLon: 76.8183,
      centerLabel: 'Chandigarh (Sukhna Lake Basin)',
      radiusKm: 10,
      places: [],
      coverageBbox: state.coverageBbox,
    };
  } catch {
    // Keep functional defaults if config endpoint is temporarily unreachable
  }
}

void bootstrap();
