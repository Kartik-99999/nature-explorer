import {
  ArrowDown,
  ArrowUpRight,
  ChevronDown,
  CircleHelp,
  Compass,
  Crosshair,
  Droplet,
  Droplets,
  Eye,
  Layers,
  MapPin,
  Moon,
  Mountain,
  Search,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Trees,
  TriangleAlert,
  Umbrella,
  Waves,
  Wind,
  type IconNode,
} from 'lucide';

function escapeAttr(val: string | number): string {
  return String(val)
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

export function renderLucideSvg(
  node: IconNode,
  opts: { size?: number; className?: string; strokeWidth?: number } = {},
): string {
  const size = opts.size ?? 16;
  const strokeWidth = opts.strokeWidth ?? 1.9;
  const cls = opts.className ? ` class="${escapeAttr(opts.className)}"` : '';
  const children = node
    .map(([tag, attrs]) => {
      const attrStr = Object.entries(attrs)
        .map(([k, v]) => `${escapeAttr(k)}="${escapeAttr(v)}"`)
        .join(' ');
      return `<${tag} ${attrStr}/>`;
    })
    .join('');

  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${strokeWidth}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"${cls}>${children}</svg>`;
}

const TERRAIN_ICONS: Record<string, IconNode> = {
  hills_peaks: Mountain,
  forests: Trees,
  rivers: Waves,
  streams: Wind,
  lakes: Droplets,
  ponds: Droplet,
  waterfalls: ArrowDown,
  springs: Sparkles,
  beaches: Umbrella,
};

export function terrainIconSvg(
  terrainId: string,
  size = 16,
  className = 'ui-icon',
): string {
  const node = TERRAIN_ICONS[terrainId] ?? Compass;
  return renderLucideSvg(node, { size, className });
}

export function accessIconSvg(accessStatus: string, size = 13): string {
  if (accessStatus === 'public') {
    return renderLucideSvg(ShieldCheck, { size, className: 'ui-icon' });
  }
  if (accessStatus === 'permissive') {
    return renderLucideSvg(Eye, { size, className: 'ui-icon' });
  }
  if (accessStatus === 'restricted') {
    return renderLucideSvg(ShieldAlert, { size, className: 'ui-icon' });
  }
  return renderLucideSvg(CircleHelp, { size, className: 'ui-icon' });
}

const UI_ICONS = {
  compass: Compass,
  sliders: SlidersHorizontal,
  moon: Moon,
  sun: Sun,
  layers: Layers,
  chevronDown: ChevronDown,
  crosshair: Crosshair,
  triangleAlert: TriangleAlert,
  eye: Eye,
  arrowUpRight: ArrowUpRight,
  mapPin: MapPin,
  search: Search,
  mountain: Mountain,
  trees: Trees,
  waves: Waves,
  droplets: Droplets,
} as const;

export type UiIconName = keyof typeof UI_ICONS;

export function uiIconSvg(
  name: UiIconName,
  size = 16,
  className = 'ui-icon',
  strokeWidth = 1.9,
): string {
  return renderLucideSvg(UI_ICONS[name], { size, className, strokeWidth });
}
