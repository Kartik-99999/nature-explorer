import { uiIconSvg } from './icons';
import type { TopographySummary, TopographySummaryPeak } from './types';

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

interface RidgePoint {
  x: number;
  y: number;
  peak?: TopographySummaryPeak;
}

function buildSmoothPath(points: RidgePoint[]): string {
  if (points.length === 0) return '';
  if (points.length === 1) return `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;

  let d = `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[i];
    const p1 = points[i + 1];
    const dx = (p1.x - p0.x) * 0.45;
    const cp1x = p0.x + dx;
    const cp1y = p0.y;
    const cp2x = p1.x - dx;
    const cp2y = p1.y;
    d += ` C ${cp1x.toFixed(1)} ${cp1y.toFixed(1)}, ${cp2x.toFixed(1)} ${cp2y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
  }
  return d;
}

function estimatePathLength(points: RidgePoint[]): number {
  let len = 0;
  for (let i = 0; i < points.length - 1; i++) {
    const dx = points[i + 1].x - points[i].x;
    const dy = points[i + 1].y - points[i].y;
    len += Math.hypot(dx, dy);
  }
  return Math.max(400, Math.round(len * 1.15));
}

export function renderElevationDock(
  container: HTMLElement,
  summary: TopographySummary | undefined,
  selectedPlaceId: string | null,
  onSelectPeak: (placeId: string) => void,
): void {
  if (!summary || !summary.enabled || !summary.peaks || summary.peaks.length === 0) {
    container.hidden = true;
    container.innerHTML = '';
    return;
  }

  container.hidden = false;
  const peaks = summary.peaks;
  const maxEle = summary.max_elevation_m ?? Math.max(...peaks.map((p) => p.elevation_m));
  const rawMin = summary.min_elevation_m ?? Math.min(...peaks.map((p) => p.elevation_m));
  const floorEle = Math.max(0, Math.floor((rawMin - 180) / 100) * 100);
  const span = Math.max(maxEle - floorEle, 250);

  const chartLeft = 64;
  const chartRight = 704;
  const chartTop = 20;
  const chartBottom = 88;
  const chartHeight = chartBottom - chartTop;

  const yForEle = (ele: number): number => {
    const ratio = Math.max(0.08, Math.min(1, (ele - floorEle) / span));
    return chartBottom - ratio * chartHeight;
  };

  // Compute summit X positions and weave natural intervening saddles
  const n = peaks.length;
  const usableWidth = chartRight - chartLeft;
  const ridgePoints: RidgePoint[] = [];

  // Left foothill approach shoulder
  const firstPeak = peaks[0];
  const firstY = yForEle(firstPeak.elevation_m);
  ridgePoints.push({ x: chartLeft, y: Math.min(chartBottom, firstY + 28) });

  const summitCoords: Array<{ x: number; y: number; peak: TopographySummaryPeak }> = [];
  for (let i = 0; i < n; i++) {
    const peak = peaks[i];
    const x =
      n === 1
        ? chartLeft + usableWidth * 0.5
        : chartLeft + 44 + ((usableWidth - 88) * i) / (n - 1);
    const y = yForEle(peak.elevation_m);

    if (i > 0) {
      const prev = summitCoords[i - 1];
      const saddleX = (prev.x + x) * 0.5;
      const saddleDrop = Math.min(26, Math.max(12, Math.abs(prev.y - y) * 0.35 + 14));
      const saddleY = Math.min(chartBottom - 4, Math.max(prev.y, y) + saddleDrop);
      ridgePoints.push({ x: saddleX, y: saddleY });
    }

    ridgePoints.push({ x, y, peak });
    summitCoords.push({ x, y, peak });
  }

  // Right foothill descent shoulder
  const lastY = summitCoords[summitCoords.length - 1].y;
  ridgePoints.push({ x: chartRight, y: Math.min(chartBottom, lastY + 26) });

  const ridgePathD = buildSmoothPath(ridgePoints);
  const areaPathD = `${ridgePathD} L ${chartRight} ${chartBottom + 4} L ${chartLeft} ${chartBottom + 4} Z`;
  const approxLen = estimatePathLength(ridgePoints);

  const midEle = Math.round((maxEle + floorEle) / 2);
  const medianY =
    summary.median_elevation_m != null ? yForEle(summary.median_elevation_m) : null;

  const medianText =
    summary.median_elevation_m != null
      ? `Median summit: ${Math.round(summary.median_elevation_m).toLocaleString()} m`
      : '';

  const nodesSvg = summitCoords
    .map(({ x, y, peak }) => {
      const isSelected = peak.id === selectedPlaceId;
      const rankLabel = peak.local_relief_ranking != null ? `#${peak.local_relief_ranking}` : '';
      return `
        <g class="ridge-node" data-svg-peak-id="${escapeHtml(peak.id)}" data-selected="${isSelected ? 'true' : 'false'}" tabindex="0" role="button" aria-pressed="${isSelected ? 'true' : 'false'}" aria-label="Select ${escapeHtml(peak.name)} (${Math.round(peak.elevation_m).toLocaleString()} m)">
          <line class="ridge-drop-line" x1="${x.toFixed(1)}" y1="${y.toFixed(1)}" x2="${x.toFixed(1)}" y2="${chartBottom + 2}" aria-hidden="true" />
          <circle class="ridge-hit-target" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="14" fill="transparent" />
          <circle class="ridge-node-halo" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${isSelected ? 8 : 5.5}" />
          <circle class="ridge-node-dot" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${isSelected ? 4.5 : 3.2}" />
          <text class="ridge-node-label" x="${x.toFixed(1)}" y="${Math.max(12, y - 9).toFixed(1)}" text-anchor="middle" aria-hidden="true">${escapeHtml(rankLabel ? `${rankLabel} · ${Math.round(peak.elevation_m).toLocaleString()} m` : `${Math.round(peak.elevation_m).toLocaleString()} m`)}</text>
        </g>
      `;
    })
    .join('');

  const medianLineSvg =
    medianY != null
      ? `<line class="ridge-median-line" x1="${chartLeft}" y1="${medianY.toFixed(1)}" x2="${chartRight}" y2="${medianY.toFixed(1)}" aria-hidden="true" />`
      : '';

  const svgHtml = `
    <div class="ridge-svg-frame">
      <svg
        class="ridge-profile-svg"
        viewBox="0 0 720 100"
        preserveAspectRatio="xMidYMid meet"
        role="group"
        aria-label="Topographic ridge elevation profile across ${peaks.length} peaks"
      >
        <defs>
          <linearGradient id="atlas-ridge-fill" x1="0%" y1="0%" x2="0%" y2="100%">
            <stop offset="0%" style="stop-color: var(--ridge-fill-top)" />
            <stop offset="100%" style="stop-color: var(--ridge-fill-bottom)" />
          </linearGradient>
        </defs>

        <line class="ridge-grid-line" x1="${chartLeft}" y1="${chartTop}" x2="${chartRight}" y2="${chartTop}" aria-hidden="true" />
        <line class="ridge-grid-line" x1="${chartLeft}" y1="${((chartTop + chartBottom) / 2).toFixed(1)}" x2="${chartRight}" y2="${((chartTop + chartBottom) / 2).toFixed(1)}" aria-hidden="true" />
        <line class="ridge-datum-line" x1="${chartLeft}" y1="${chartBottom + 4}" x2="${chartRight}" y2="${chartBottom + 4}" aria-hidden="true" />
        ${medianLineSvg}

        <text class="ridge-axis-tick" x="${chartLeft - 8}" y="${chartTop + 4}" text-anchor="end" aria-hidden="true">${Math.round(maxEle).toLocaleString()} m</text>
        <text class="ridge-axis-tick" x="${chartLeft - 8}" y="${((chartTop + chartBottom) / 2 + 4).toFixed(1)}" text-anchor="end" aria-hidden="true">${midEle.toLocaleString()} m</text>
        <text class="ridge-axis-tick" x="${chartLeft - 8}" y="${chartBottom + 4}" text-anchor="end" aria-hidden="true">${floorEle.toLocaleString()} m</text>

        <path class="ridge-area-path" d="${areaPathD}" fill="url(#atlas-ridge-fill)" aria-hidden="true" />
        <path class="ridge-contour-path" d="${ridgePathD}" style="--ridge-len: ${approxLen};" aria-hidden="true" />
        ${nodesSvg}
      </svg>
    </div>
  `;

  const buttonsHtml = peaks
    .map((peak) => {
      const isSelected = peak.id === selectedPlaceId;
      const sourceMark = peak.elevation_source === 'tag_converted_feet' ? ' (conv.)' : '';
      const viewpointMark = peak.is_viewpoint_indicated ? ' · Lookout' : '';
      const rankBadge =
        peak.local_relief_ranking != null ? `#${peak.local_relief_ranking}` : '';
      const eyeBadge = peak.is_viewpoint_indicated
        ? `<span class="peak-lookout-dot" title="Scenic Viewpoint" aria-hidden="true">${uiIconSvg('eye', 12, 'ui-icon')}</span>`
        : '';

      return `
        <button
          type="button"
          class="peak-bar-btn"
          data-peak-id="${escapeHtml(peak.id)}"
          aria-pressed="${isSelected ? 'true' : 'false'}"
          title="${escapeHtml(peak.name)} — ${peak.elevation_m.toLocaleString()} m${sourceMark}${viewpointMark}"
        >
          <span class="peak-btn-top">
            ${rankBadge ? `<span class="peak-rank-tag mono-value">${escapeHtml(rankBadge)}</span>` : ''}
            <span class="peak-bar-val mono-value">${Math.round(peak.elevation_m).toLocaleString()} m</span>
            ${eyeBadge}
          </span>
          <span class="peak-bar-name">${escapeHtml(peak.name)}</span>
        </button>
      `;
    })
    .join('');

  container.innerHTML = `
    <div class="elevation-dock-header">
      <div class="elevation-dock-title-group">
        <h2 class="control-section-title elevation-dock-title">${uiIconSvg('mountain', 15, 'ui-icon')} Summit Elevation Profile</h2>
        <span class="elevation-dock-meta">${summary.elevated_count ?? peaks.length} peaks with verified or converted OSM elevations${medianText ? ` · ${escapeHtml(medianText)}` : ''}</span>
      </div>
      <span class="coord-caption">${escapeHtml(summary.terminology_note ?? '')}</span>
    </div>
    ${svgHtml}
    <div class="elevation-peaks-strip" role="group" aria-label="Measured summit elevations">
      ${buttonsHtml}
    </div>
  `;

  container.querySelectorAll<HTMLButtonElement>('[data-peak-id]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const pid = btn.getAttribute('data-peak-id');
      if (pid) onSelectPeak(pid);
    });
  });

  container.querySelectorAll<SVGGElement>('[data-svg-peak-id]').forEach((node) => {
    node.addEventListener('click', () => {
      const pid = node.getAttribute('data-svg-peak-id');
      if (pid) onSelectPeak(pid);
    });
    node.addEventListener('keydown', (evt) => {
      if (evt.key === 'Enter' || evt.key === ' ') {
        evt.preventDefault();
        const pid = node.getAttribute('data-svg-peak-id');
        if (pid) onSelectPeak(pid);
      }
    });
  });
}
