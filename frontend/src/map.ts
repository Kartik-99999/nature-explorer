import L from 'leaflet';
import { terrainIconSvg, uiIconSvg } from './icons';
import type { BoundingBox, EnrichedPlace } from './types';

export type BasemapKind = 'offline-grid' | 'osm-standard' | 'opentopo';

export interface ViewportTelemetry {
  latitude: number;
  longitude: number;
  zoom: number;
}

function escapeHtml(text: string): string {
  const map: Record<string, string> = {
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  };
  return text.replace(/[&<>"']/g, (ch) => map[ch] ?? ch);
}

interface RgbColor {
  r: number;
  g: number;
  b: number;
}

interface ReliefPalette {
  isNight: boolean;
  paper: string;
  valley: RgbColor;
  foothill: RgbColor;
  upland: RgbColor;
  ridge: RgbColor;
  contourMinor: string;
  contourMajor: string;
  hydro: string;
  grid: string;
  crosshair: string;
  coverage: string;
  radius: string;
  origin: string;
}

function parseHexColor(hex: string, fallback: RgbColor): RgbColor {
  const clean = hex.trim().replace(/^#/, '');
  if (clean.length === 3) {
    const r = parseInt(clean[0] + clean[0], 16);
    const g = parseInt(clean[1] + clean[1], 16);
    const b = parseInt(clean[2] + clean[2], 16);
    if (!Number.isNaN(r)) return { r, g, b };
  }
  if (clean.length === 6) {
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    if (!Number.isNaN(r)) return { r, g, b };
  }
  return fallback;
}

function readReliefPalette(): ReliefPalette {
  const isNight = document.documentElement.getAttribute('data-theme') === 'night';
  const styles =
    typeof getComputedStyle === 'function'
      ? getComputedStyle(document.documentElement)
      : null;

  const token = (name: string, fallback: string): string => {
    const v = styles?.getPropertyValue(name)?.trim();
    return v && v.length > 0 ? v : fallback;
  };

  return {
    isNight,
    paper: token('--relief-paper', isNight ? '#111b16' : '#ecf0e8'),
    valley: parseHexColor(
      token('--relief-valley', isNight ? '#0e1814' : '#e3ece4'),
      { r: 227, g: 236, b: 228 },
    ),
    foothill: parseHexColor(
      token('--relief-foothill', isNight ? '#14231c' : '#d9e5d7'),
      { r: 217, g: 229, b: 215 },
    ),
    upland: parseHexColor(
      token('--relief-upland', isNight ? '#1b2920' : '#e5e4d6'),
      { r: 229, g: 228, b: 214 },
    ),
    ridge: parseHexColor(
      token('--relief-ridge', isNight ? '#26271f' : '#ebe0d1'),
      { r: 235, g: 224, b: 209 },
    ),
    contourMinor: token(
      '--relief-contour-minor',
      isNight ? 'rgba(102, 168, 138, 0.16)' : 'rgba(124, 91, 56, 0.22)',
    ),
    contourMajor: token(
      '--relief-contour-major',
      isNight ? 'rgba(224, 145, 86, 0.34)' : 'rgba(108, 66, 33, 0.42)',
    ),
    hydro: token(
      '--relief-hydro',
      isNight ? 'rgba(88, 176, 223, 0.22)' : 'rgba(13, 92, 138, 0.24)',
    ),
    grid: token(
      '--relief-grid',
      isNight ? 'rgba(82, 183, 151, 0.08)' : 'rgba(23, 89, 74, 0.09)',
    ),
    crosshair: token(
      '--relief-crosshair',
      isNight ? 'rgba(82, 183, 151, 0.24)' : 'rgba(23, 89, 74, 0.28)',
    ),
    coverage: token('--relief-coverage', isNight ? '#52b797' : '#17594a'),
    radius: token('--relief-radius', isNight ? '#58b0df' : '#0d5c8a'),
    origin: token('--relief-origin', isNight ? '#ef7d74' : '#a62c22'),
  };
}

function lerpColor(a: RgbColor, b: RgbColor, t: number): RgbColor {
  const c = Math.max(0, Math.min(1, t));
  return {
    r: a.r + (b.r - a.r) * c,
    g: a.g + (b.g - a.g) * c,
    b: a.b + (b.b - a.b) * c,
  };
}

function hash2d(ix: number, iy: number): number {
  let h = Math.imul(ix, 374761393) + Math.imul(iy, 668265263);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

function smoothstep(t: number): number {
  return t * t * t * (t * (t * 6 - 15) + 10);
}

function valueNoise2d(x: number, y: number): number {
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const fx = smoothstep(x - ix);
  const fy = smoothstep(y - iy);

  const v00 = hash2d(ix, iy);
  const v10 = hash2d(ix + 1, iy);
  const v01 = hash2d(ix, iy + 1);
  const v11 = hash2d(ix + 1, iy + 1);

  const nx0 = v00 + (v10 - v00) * fx;
  const nx1 = v01 + (v11 - v01) * fx;
  return nx0 + (nx1 - nx0) * fy;
}

function terrainElevationAt(wx: number, wy: number): number {
  // Multi-octave rolling foothill mass + ridge-folded crest line
  let base = 0;
  let amp = 0.52;
  let freq = 1.0;
  for (let o = 0; o < 4; o++) {
    base += amp * valueNoise2d(wx * freq, wy * freq);
    freq *= 2.04;
    amp *= 0.5;
  }

  let ridge = 0;
  let rAmp = 0.46;
  let rFreq = 1.35;
  let weight = 1.0;
  for (let o = 0; o < 3; o++) {
    const n = valueNoise2d(wx * rFreq + 17.3, wy * rFreq - 9.7);
    const signal = 1.0 - Math.abs(n * 2.0 - 1.0);
    const sharpened = signal * signal * weight;
    weight = Math.max(0.25, Math.min(1.0, sharpened * 1.4));
    ridge += sharpened * rAmp;
    rFreq *= 2.12;
    rAmp *= 0.48;
  }

  return Math.max(0, Math.min(1, base * 0.58 + ridge * 0.42));
}

function traceContourLevel(
  ctx: CanvasRenderingContext2D,
  grid: Float32Array,
  cells: number,
  cellPx: number,
  level: number,
): void {
  const stride = cells + 1;
  ctx.beginPath();

  const interp = (a: number, b: number): number => {
    const diff = b - a;
    if (Math.abs(diff) < 1e-6) return 0.5;
    return Math.max(0, Math.min(1, (level - a) / diff));
  };

  for (let r = 0; r < cells; r++) {
    const y0 = r * cellPx;
    const y1 = (r + 1) * cellPx;
    const rowOff = r * stride;
    const nextOff = (r + 1) * stride;

    for (let c = 0; c < cells; c++) {
      const v0 = grid[rowOff + c]; // top-left
      const v1 = grid[rowOff + c + 1]; // top-right
      const v2 = grid[nextOff + c + 1]; // bottom-right
      const v3 = grid[nextOff + c]; // bottom-left

      const idx =
        (v0 >= level ? 8 : 0) |
        (v1 >= level ? 4 : 0) |
        (v2 >= level ? 2 : 0) |
        (v3 >= level ? 1 : 0);

      if (idx === 0 || idx === 15) continue;

      const x0 = c * cellPx;
      const x1 = (c + 1) * cellPx;

      const topX = x0 + interp(v0, v1) * cellPx;
      const rightY = y0 + interp(v1, v2) * cellPx;
      const botX = x0 + interp(v3, v2) * cellPx;
      const leftY = y0 + interp(v0, v3) * cellPx;

      const seg = (ax: number, ay: number, bx: number, by: number): void => {
        ctx.moveTo(ax, ay);
        ctx.lineTo(bx, by);
      };

      switch (idx) {
        case 1:
        case 14:
          seg(x0, leftY, botX, y1);
          break;
        case 2:
        case 13:
          seg(botX, y1, x1, rightY);
          break;
        case 3:
        case 12:
          seg(x0, leftY, x1, rightY);
          break;
        case 4:
        case 11:
          seg(topX, y0, x1, rightY);
          break;
        case 5:
          seg(x0, leftY, topX, y0);
          seg(botX, y1, x1, rightY);
          break;
        case 6:
        case 9:
          seg(topX, y0, botX, y1);
          break;
        case 7:
        case 8:
          seg(x0, leftY, topX, y0);
          break;
        case 10:
          seg(topX, y0, x1, rightY);
          seg(x0, leftY, botX, y1);
          break;
      }
    }
  }

  ctx.stroke();
}

/**
 * Procedural Shaded Relief & Marching-Squares Contour Tile Layer.
 * Continuous across tile borders via global Web Mercator normalized coordinates
 * so panning/zooming offline produces a cohesive SwissTopo-inspired terrain canvas.
 */
function createSurveyGraticuleLayer(): L.GridLayer {
  const Graticule = L.GridLayer.extend({
    createTile(coords: L.Coords) {
      const tile = document.createElement('canvas');
      const size = this.getTileSize();
      tile.width = size.x;
      tile.height = size.y;
      const ctx = tile.getContext('2d');
      if (!ctx) return tile;

      const pal = readReliefPalette();
      ctx.fillStyle = pal.paper;
      ctx.fillRect(0, 0, size.x, size.y);

      const cells = 64;
      const stride = cells + 1;
      const cellPx = size.x / cells;
      const nTiles = Math.pow(2, coords.z);
      const worldScale = 2400; // Shivalik foothill scale across z8..z15
      const grid = new Float32Array(stride * stride);

      for (let r = 0; r <= cells; r++) {
        const vNorm = (coords.y + r / cells) / nTiles;
        const wy = vNorm * worldScale;
        const rowOff = r * stride;
        for (let c = 0; c <= cells; c++) {
          const uNorm = (coords.x + c / cells) / nTiles;
          const wx = uNorm * worldScale;
          grid[rowOff + c] = terrainElevationAt(wx, wy);
        }
      }

      // Render smooth NW hillshade + hypsometric elevation wash onto 64x64 raster
      const offCanvas = document.createElement('canvas');
      offCanvas.width = cells;
      offCanvas.height = cells;
      const offCtx = offCanvas.getContext('2d');
      if (offCtx) {
        const img = offCtx.createImageData(cells, cells);
        const data = img.data;
        const shadeRange = pal.isNight ? 28 : 38;

        for (let r = 0; r < cells; r++) {
          const rowOff = r * stride;
          const nextOff = (r + 1) * stride;
          for (let c = 0; c < cells; c++) {
            const h0 = grid[rowOff + c];
            const hx = grid[rowOff + c + 1];
            const hy = grid[nextOff + c];
            const h = (h0 + hx + hy) / 3;

            let col: RgbColor;
            if (h < 0.36) {
              col = lerpColor(pal.valley, pal.foothill, (h - 0.14) / 0.22);
            } else if (h < 0.58) {
              col = lerpColor(pal.foothill, pal.upland, (h - 0.36) / 0.22);
            } else {
              col = lerpColor(pal.upland, pal.ridge, (h - 0.58) / 0.26);
            }

            // Crisp NW directional Lambertian hillshade relief
            const slopeX = (hx - h0) * 18;
            const slopeY = (hy - h0) * 18;
            const nz = 1.0 / Math.hypot(slopeX, slopeY, 1.0);
            const ndotl = (-slopeX * 0.66 - slopeY * 0.66 + 0.36) * nz;
            const light = (ndotl - 0.34) * shadeRange;

            const p = (r * cells + c) * 4;
            data[p] = Math.max(0, Math.min(255, Math.round(col.r + light)));
            data[p + 1] = Math.max(0, Math.min(255, Math.round(col.g + light)));
            data[p + 2] = Math.max(0, Math.min(255, Math.round(col.b + light)));
            data[p + 3] = 255;
          }
        }
        offCtx.putImageData(img, 0, 0);
        ctx.imageSmoothingEnabled = true;
        ctx.drawImage(offCanvas, 0, 0, size.x, size.y);
      }

      // Delicate valley hydrographic trace along lower thalweg band
      ctx.save();
      ctx.strokeStyle = pal.hydro;
      ctx.lineWidth = 1.1;
      ctx.setLineDash([5, 4]);
      traceContourLevel(ctx, grid, cells, cellPx, 0.25);
      ctx.restore();

      // Organic topographic contours via Marching Squares (every 3rd is a Major Index Contour)
      const contourLevels = [0.22, 0.29, 0.36, 0.43, 0.50, 0.57, 0.64, 0.71, 0.78];
      for (let i = 0; i < contourLevels.length; i++) {
        const isMajor = i % 3 === 1;
        ctx.strokeStyle = isMajor ? pal.contourMajor : pal.contourMinor;
        ctx.lineWidth = isMajor ? 1.2 : 0.65;
        traceContourLevel(ctx, grid, cells, cellPx, contourLevels[i]);
      }

      // Minimal sparse survey registration crosshairs without noisy square grid tiles
      ctx.strokeStyle = pal.crosshair;
      ctx.lineWidth = 1;
      const mid = size.x * 0.5;
      ctx.beginPath();
      ctx.moveTo(mid - 5, mid + 0.5);
      ctx.lineTo(mid + 5, mid + 0.5);
      ctx.moveTo(mid + 0.5, mid - 5);
      ctx.lineTo(mid + 0.5, mid + 5);
      ctx.stroke();

      return tile;
    },
  });
  return new (Graticule as unknown as new () => L.GridLayer)();
}

function zoomForRadius(radiusKm: number): number {
  if (radiusKm <= 3) return 14;
  if (radiusKm <= 7) return 13;
  if (radiusKm <= 15) return 11;
  if (radiusKm <= 35) return 10;
  if (radiusKm <= 70) return 9;
  return 8;
}

export class AtlasMapController {
  private map: L.Map;
  private graticuleLayer: L.GridLayer;
  private tileOverlay: L.TileLayer | null = null;
  private radiusLayerGroup = L.layerGroup();
  private coverageLayerGroup = L.layerGroup();
  private markersLayerGroup = L.layerGroup();
  private boundsHighlightGroup = L.layerGroup();
  private markersById = new Map<string, L.Marker>();
  private placesById = new Map<string, EnrichedPlace>();
  private selectedId: string | null = null;
  private coverageBbox: BoundingBox | null = null;
  private showCoverage = true;
  private onMarkerSelect: (placeId: string) => void;
  private onViewportTelemetry?: (telemetry: ViewportTelemetry) => void;
  private currentCenter: [number, number] = [30.7425, 76.8183];
  private currentRadiusKm = 10;

  constructor(
    containerId: string,
    onMarkerSelect: (placeId: string) => void,
    onViewportTelemetry?: (telemetry: ViewportTelemetry) => void,
  ) {
    this.onMarkerSelect = onMarkerSelect;
    this.onViewportTelemetry = onViewportTelemetry;

    this.map = L.map(containerId, {
      center: [30.7425, 76.8183],
      zoom: 11,
      zoomControl: false,
    });

    L.control.zoom({ position: 'topright' }).addTo(this.map);
    L.control.scale({ position: 'bottomleft', imperial: false, metric: true }).addTo(this.map);

    this.graticuleLayer = createSurveyGraticuleLayer().addTo(this.map);
    this.coverageLayerGroup.addTo(this.map);
    this.radiusLayerGroup.addTo(this.map);
    this.boundsHighlightGroup.addTo(this.map);
    this.markersLayerGroup.addTo(this.map);

    const emitTelemetry = (lat?: number, lng?: number): void => {
      if (!this.onViewportTelemetry) return;
      const c = lat !== undefined && lng !== undefined ? { lat, lng } : this.map.getCenter();
      this.onViewportTelemetry({
        latitude: c.lat,
        longitude: c.lng,
        zoom: this.map.getZoom(),
      });
    };

    this.map.on('moveend zoomend', () => emitTelemetry());
    this.map.on('mousemove', (evt: L.LeafletMouseEvent) => {
      emitTelemetry(evt.latlng.lat, evt.latlng.lng);
    });
    this.setVisualView([30.7425, 76.8183], 11, false);
    emitTelemetry();
  }

  private hasDesktopDossier(): boolean {
    if (typeof window === 'undefined' || window.innerWidth <= 960) return false;
    const shell = document.querySelector('.atlas-shell');
    return shell?.getAttribute('data-dossier-collapsed') !== 'true';
  }

  private getVisualCenter(target: [number, number], zoom: number): L.LatLngExpression {
    if (!this.hasDesktopDossier()) return target;
    const pt = this.map.project(target, zoom);
    // Offset map center left so the search locus rests visually centered inside the open canvas
    const shifted = pt.subtract(L.point(198, 22));
    return this.map.unproject(shifted, zoom);
  }

  private setVisualView(target: [number, number], zoom: number, animate = false): void {
    const visualCenter = this.getVisualCenter(target, zoom);
    this.map.setView(visualCenter, zoom, { animate });
  }

  setBasemap(kind: BasemapKind): void {
    if (this.tileOverlay) {
      this.map.removeLayer(this.tileOverlay);
      this.tileOverlay = null;
    }

    if (kind === 'osm-standard') {
      this.tileOverlay = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '© OpenStreetMap contributors',
        maxZoom: 19,
      });
    } else if (kind === 'opentopo') {
      this.tileOverlay = L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', {
        attribution: '© OpenStreetMap contributors, SRTM | OpenTopoMap',
        maxZoom: 17,
      });
    }

    if (this.tileOverlay) {
      this.tileOverlay.on('tileerror', () => {
        // Underlying relief canvas remains visible beneath; avoid crashing offline
      });
      this.tileOverlay.addTo(this.map);
    }
  }

  refreshTheme(): void {
    this.graticuleLayer.redraw();
    if (this.coverageBbox && this.showCoverage) {
      this.setCoverageOverlay(this.coverageBbox, true);
    }
  }

  setCoverageOverlay(bbox: BoundingBox | null, visible: boolean): void {
    this.coverageBbox = bbox;
    this.showCoverage = visible;
    this.coverageLayerGroup.clearLayers();

    if (!bbox || !visible) return;
    const pal = readReliefPalette();

    const rect = L.rectangle(
      [
        [bbox.min_lat, bbox.min_lon],
        [bbox.max_lat, bbox.max_lon],
      ],
      {
        color: pal.coverage,
        weight: 2,
        dashArray: '7 5',
        fillColor: pal.coverage,
        fillOpacity: 0.04,
        interactive: true,
      },
    );
    rect.bindTooltip(
      `Indexed Regional Extract Envelope (${bbox.min_lat.toFixed(2)}°N–${bbox.max_lat.toFixed(2)}°N, ${bbox.min_lon.toFixed(2)}°E–${bbox.max_lon.toFixed(2)}°E)`,
      { sticky: true },
    );
    rect.addTo(this.coverageLayerGroup);
  }

  renderSearchScene(params: {
    centerLat: number;
    centerLon: number;
    centerLabel: string;
    radiusKm: number;
    places: EnrichedPlace[];
    coverageBbox?: BoundingBox | null;
  }): void {
    this.radiusLayerGroup.clearLayers();
    this.markersLayerGroup.clearLayers();
    this.boundsHighlightGroup.clearLayers();
    this.markersById.clear();
    this.placesById.clear();
    this.selectedId = null;
    this.currentCenter = [params.centerLat, params.centerLon];
    this.currentRadiusKm = params.radiusKm;

    if (params.coverageBbox !== undefined) {
      this.setCoverageOverlay(params.coverageBbox, this.showCoverage);
    }

    const pal = readReliefPalette();
    const originLatLng: L.LatLngExpression = [params.centerLat, params.centerLon];

    // Geodesic radius boundary
    L.circle(originLatLng, {
      radius: params.radiusKm * 1000,
      color: pal.radius,
      weight: 2,
      dashArray: '5 4',
      fillColor: pal.radius,
      fillOpacity: 0.06,
    })
      .bindTooltip(`Search radius: ${params.radiusKm.toFixed(1)} km`)
      .addTo(this.radiusLayerGroup);

    // Search origin crosshair beacon with gentle radar pulse
    const originIcon = L.divIcon({
      className: 'atlas-pin-host',
      html: `<div class="atlas-origin-wrap" title="Search Origin">
        <span class="atlas-origin-pulse" aria-hidden="true"></span>
        <span class="atlas-origin-beacon">${uiIconSvg('crosshair', 14, 'pin-svg', 2.2)}</span>
      </div>`,
      iconSize: [28, 28],
      iconAnchor: [14, 14],
    });
    L.marker(originLatLng, { icon: originIcon })
      .bindPopup(
        `<div class="atlas-popup">
          <div class="atlas-popup-title">${escapeHtml(params.centerLabel)}</div>
          <div class="atlas-popup-meta mono-value">${params.centerLat.toFixed(4)}°N, ${params.centerLon.toFixed(4)}°E</div>
          <div class="atlas-popup-row"><strong>Search Radius:</strong> ${params.radiusKm.toFixed(1)} km</div>
        </div>`,
      )
      .addTo(this.radiusLayerGroup);

    // Plot places with custom inline SVG cartographic crests
    for (const place of params.places) {
      this.placesById.set(place.id, place);
      const isPeak = place.terrain_category === 'hills_peaks';
      const iconHtml = this.buildPinHtml(place, false);
      const pinSize = isPeak ? 28 : 24;
      const marker = L.marker([place.latitude, place.longitude], {
        icon: L.divIcon({
          className: 'atlas-pin-host',
          html: iconHtml,
          iconSize: [pinSize, pinSize],
          iconAnchor: [pinSize / 2, pinSize / 2],
        }),
      });

      marker.bindTooltip(`${place.display_name} (${place.distance_display})`, {
        direction: 'top',
        offset: [0, -10],
      });
      const leftPad = this.hasDesktopDossier() ? 444 : 20;
      marker.bindPopup(this.buildPopupHtml(place), {
        maxWidth: 276,
        autoPanPaddingTopLeft: L.point(leftPad, 96),
        autoPanPaddingBottomRight: L.point(24, 196),
      });
      marker.on('click', () => {
        this.selectPlace(place.id, false);
        this.onMarkerSelect(place.id);
      });

      marker.addTo(this.markersLayerGroup);
      this.markersById.set(place.id, marker);
    }

    const z = zoomForRadius(params.radiusKm);
    this.setVisualView([params.centerLat, params.centerLon], z, false);
    this.invalidateSize();
  }

  selectPlace(placeId: string | null, panTo = true): void {
    if (this.selectedId && this.markersById.has(this.selectedId)) {
      const prevPlace = this.placesById.get(this.selectedId);
      const prevMarker = this.markersById.get(this.selectedId);
      if (prevPlace && prevMarker) {
        const isPeak = prevPlace.terrain_category === 'hills_peaks';
        const pinSize = isPeak ? 28 : 24;
        prevMarker.setIcon(
          L.divIcon({
            className: 'atlas-pin-host',
            html: this.buildPinHtml(prevPlace, false),
            iconSize: [pinSize, pinSize],
            iconAnchor: [pinSize / 2, pinSize / 2],
          }),
        );
      }
    }

    this.boundsHighlightGroup.clearLayers();
    this.selectedId = placeId;

    if (!placeId) return;
    const place = this.placesById.get(placeId);
    const marker = this.markersById.get(placeId);
    if (!place || !marker) return;

    const isPeak = place.terrain_category === 'hills_peaks';
    const selSize = isPeak ? 32 : 28;
    marker.setIcon(
      L.divIcon({
        className: 'atlas-pin-host',
        html: this.buildPinHtml(place, true),
        iconSize: [selSize, selSize],
        iconAnchor: [selSize / 2, selSize / 2],
      }),
    );

    if (place.bounds) {
      const [minLat, minLon, maxLat, maxLon] = place.bounds;
      if (maxLat > minLat || maxLon > minLon) {
        L.rectangle(
          [
            [minLat, minLon],
            [maxLat, maxLon],
          ],
          {
            color: place.carto_style?.color ?? '#8f4b1e',
            weight: 2,
            dashArray: '4 4',
            fillOpacity: 0.08,
          },
        ).addTo(this.boundsHighlightGroup);
      }
    }

    if (panTo) {
      const z = this.map.getZoom();
      const reduceMotion =
        typeof window !== 'undefined' &&
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      this.map.panTo(this.getVisualCenter([place.latitude, place.longitude], z), {
        animate: !reduceMotion,
      });
      marker.openPopup();
    }
  }

  invalidateSize(recenter = false): void {
    if (recenter) {
      this.map.closePopup();
    }
    setTimeout(() => {
      this.map.invalidateSize({ animate: false });
      if (recenter) {
        this.setVisualView(this.currentCenter, zoomForRadius(this.currentRadiusKm), false);
      }
    }, 60);
  }

  private buildPinHtml(place: EnrichedPlace, selected: boolean): string {
    const isPeak = place.terrain_category === 'hills_peaks';
    const svg = terrainIconSvg(place.terrain_category, isPeak ? 14 : 12, 'pin-svg');
    return `<div class="atlas-pin" data-category="${escapeHtml(place.terrain_category)}" data-peak="${isPeak}" data-selected="${selected}">${svg}</div>`;
  }

  private buildPopupHtml(place: EnrichedPlace): string {
    const categoryNames: Record<string, string> = {
      rivers: 'Rivers',
      streams: 'Streams & Brooks',
      lakes: 'Lakes & Reservoirs',
      ponds: 'Ponds',
      springs: 'Freshwater Springs',
      waterfalls: 'Waterfalls',
      hills_peaks: 'Hills & Peaks',
      forests: 'Forests & Woodlands',
      beaches: 'Beaches & Riverbanks',
    };
    const accessNames: Record<string, string> = {
      public: 'Public access',
      permissive: 'Permissive access',
      restricted: 'Restricted / private',
      unknown: 'Access unverified',
    };
    const catLabel = categoryNames[place.terrain_category] ?? place.terrain_category;
    const accLabel = accessNames[place.access_status] ?? 'Access unverified';
    const topoLine =
      place.topographic?.should_render && place.topographic.elevation_display
        ? `<div class="atlas-popup-row"><strong>Elevation:</strong> ${escapeHtml(place.topographic.elevation_display)}</div>`
        : '';
    return `
      <div class="atlas-popup">
        <div class="atlas-popup-title">${escapeHtml(place.display_name)}</div>
        <div class="atlas-popup-meta">
          ${escapeHtml(catLabel)} · <span class="mono-value">${escapeHtml(place.id)}</span>
        </div>
        <div class="atlas-popup-row">
          <strong>Distance:</strong> <span class="mono-value">${escapeHtml(place.distance_display)}</span>
        </div>
        <div class="atlas-popup-row">
          <strong>Access:</strong> ${escapeHtml(accLabel)}
          ${place.access_evidence ? `(${escapeHtml(place.access_evidence)})` : ''}
        </div>
        ${topoLine}
        <div class="atlas-popup-links">
          <a href="${escapeHtml(place.source_url)}" target="_blank" rel="noopener noreferrer">OpenStreetMap ${uiIconSvg('arrowUpRight', 12, 'ui-icon')}<span class="sr-only"> — ${escapeHtml(place.display_name)} (opens in new tab)</span></a>
          <a href="${escapeHtml(place.google_maps_url)}" target="_blank" rel="noopener noreferrer">Google Maps ${uiIconSvg('arrowUpRight', 12, 'ui-icon')}<span class="sr-only"> — ${escapeHtml(place.display_name)} (opens in new tab)</span></a>
        </div>
      </div>
    `;
  }
}
