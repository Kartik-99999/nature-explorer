import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { BoundingBox, EnrichedPlace } from './types';

export type CameraPreset = 'overview' | 'oblique' | 'zenith' | 'reset';

export interface Terrain3DSceneParams {
  centerLat: number;
  centerLon: number;
  centerLabel: string;
  radiusKm: number;
  places: readonly EnrichedPlace[];
  coverageBbox: BoundingBox | null;
}

export interface Terrain3DDiagnostics {
  webglSupported: boolean;
  isActive: boolean;
  placeCount: number;
  peakCount: number;
  exaggeration: number;
  preset: CameraPreset;
}

interface ParsedCssColor {
  color: THREE.Color;
  alpha: number;
}

interface ReliefThemePalette {
  isNight: boolean;
  paper: THREE.Color;
  paperCss: string;
  valley: THREE.Color;
  foothill: THREE.Color;
  upland: THREE.Color;
  ridge: THREE.Color;
  contourMinor: ParsedCssColor;
  contourMajor: ParsedCssColor;
  hydro: ParsedCssColor;
  grid: ParsedCssColor;
  crosshair: ParsedCssColor;
  coverage: THREE.Color;
  radius: THREE.Color;
  origin: THREE.Color;
  borderStrong: THREE.Color;
  terrainColors: Record<string, THREE.Color>;
}

interface SurfaceSample {
  elevNorm: number;
  baseReliefY: number;
  hydroMask: number;
}

interface PlaceElevationInfo {
  eleM: number;
  source: string;
}

interface PeakModulator {
  dxKm: number;
  dzKm: number;
  weight: number;
  sigmaSq2: number;
}

interface HydroModulator {
  dxKm: number;
  dzKm: number;
  depth: number;
  sigmaSq2: number;
}

interface DrapedLineEntry {
  line: THREE.Line;
  basePoints: Array<{ x: number; z: number; baseReliefY: number }>;
  yLift: number;
  dashed: boolean;
}

interface BeaconEntry {
  place: EnrichedPlace;
  dxKm: number;
  dzKm: number;
  baseReliefY: number;
  verifiedEle: PlaceElevationInfo | null;
  isPeak: boolean;
  isHydro: boolean;
  baseStemHeight: number;
  headOffsetAboveStem: number;
  headRadius: number;
  group: THREE.Group;
  pickMesh: THREE.Mesh;
  headMesh: THREE.Mesh;
  stemMesh: THREE.Mesh | null;
  haloMesh: THREE.Mesh | null;
  material: THREE.MeshStandardMaterial;
  haloMaterial: THREE.MeshBasicMaterial | null;
  categoryToken: string;
  baseColor: THREE.Color;
  topWorldPos: THREE.Vector3;
}

interface CameraTransition {
  startTimeMs: number;
  durationMs: number;
  fromPos: THREE.Vector3;
  toPos: THREE.Vector3;
  fromTarget: THREE.Vector3;
  toTarget: THREE.Vector3;
}

const DEG_TO_RAD = Math.PI / 180;
const KM_PER_DEG_LAT = 110.574;
const KM_PER_DEG_LON_AT_EQUATOR = 111.32;
const MERCATOR_WORLD_SCALE = 2400;
const TERRAIN_SEGMENTS = 112;
const SLAB_SPAN_MULTIPLIER = 2.2;
const CAMERA_TRANSITION_MS = 480;
const DRAG_CLICK_THRESHOLD_PX = 6;
const HYDRO_CATEGORIES = new Set([
  'rivers',
  'streams',
  'lakes',
  'ponds',
  'waterfalls',
  'springs',
]);

const DISCLOSURE_TEXT =
  'Procedural surface relief · Summit heights from verified OSM ele when mapped';

const TERRAIN_CATEGORY_LABELS: Record<string, string> = {
  hills_peaks: 'Hills & Peaks',
  forests: 'Forests',
  rivers: 'Rivers',
  streams: 'Streams',
  lakes: 'Lakes',
  ponds: 'Ponds',
  waterfalls: 'Waterfalls',
  springs: 'Springs',
  beaches: 'Beaches',
};

const TERRAIN_VERTEX_SHADER = /* glsl */ `
  attribute float aElevNorm;
  attribute float aHydro;

  uniform float uExaggeration;
  uniform float uDatumHeight;
  uniform float uHalfSpan;

  varying float vElevNorm;
  varying float vHydro;
  varying float vWorldHeight;
  varying float vViewDepth;
  varying float vEdgeDist;
  varying vec3 vWorldNormal;

  void main() {
    float scaledY = uDatumHeight + position.y * uExaggeration;
    vec3 displacedPos = vec3(position.x, scaledY, position.z);

    // Exact surface gradient normal transform under vertical scale E:
    // n(E) = normalize(E * nx, ny, E * nz)
    vec3 scaledNormal = normalize(vec3(
      normal.x * uExaggeration,
      max(normal.y, 0.001),
      normal.z * uExaggeration
    ));

    vec4 worldPos = modelMatrix * vec4(displacedPos, 1.0);
    vec4 mvPos = viewMatrix * worldPos;

    vElevNorm = aElevNorm;
    vHydro = aHydro;
    vWorldHeight = worldPos.y;
    vViewDepth = -mvPos.z;
    vEdgeDist = max(abs(position.x), abs(position.z)) / max(uHalfSpan, 0.001);
    vWorldNormal = normalize(mat3(modelMatrix) * scaledNormal);

    gl_Position = projectionMatrix * mvPos;
  }
`;

const TERRAIN_FRAGMENT_SHADER = /* glsl */ `
  uniform vec3 uValleyColor;
  uniform vec3 uFoothillColor;
  uniform vec3 uUplandColor;
  uniform vec3 uRidgeColor;
  uniform vec3 uContourColor;
  uniform vec3 uIndexContourColor;
  uniform float uContourAlpha;
  uniform float uIndexContourAlpha;
  uniform vec3 uWaterTint;
  uniform float uWaterAlpha;
  uniform vec3 uFogColor;
  uniform float uFogNear;
  uniform float uFogFar;
  uniform float uExaggeration;
  uniform vec3 uLightDir;
  uniform float uIsNight;

  varying float vElevNorm;
  varying float vHydro;
  varying float vWorldHeight;
  varying float vViewDepth;
  varying float vEdgeDist;
  varying vec3 vWorldNormal;

  void main() {
    float h = clamp(vElevNorm, 0.0, 1.0);

    // Hypsometric bands calibrated to Day Paper & Night Slate relief tokens
    vec3 baseColor = uValleyColor;
    if (h < 0.36) {
      baseColor = mix(uValleyColor, uFoothillColor, smoothstep(0.10, 0.36, h));
    } else if (h < 0.62) {
      baseColor = mix(uFoothillColor, uUplandColor, smoothstep(0.36, 0.62, h));
    } else {
      baseColor = mix(uUplandColor, uRidgeColor, smoothstep(0.62, 0.90, h));
    }

    // Cool hydro valley wash along carved stream/lake basins and lowest thalweg
    float thalwegWash = smoothstep(0.28, 0.12, h) * 0.42;
    float hydroBlend = clamp(max(vHydro, thalwegWash), 0.0, 1.0);
    baseColor = mix(baseColor, uWaterTint, hydroBlend * clamp(uWaterAlpha * 1.65, 0.16, 0.54));

    // NW Lambertian directional hillshade + sky hemisphere fill + ridge clarity
    vec3 n = normalize(vWorldNormal);
    vec3 l = normalize(uLightDir);
    float ndotl = max(dot(n, l), 0.0);
    float skyFill = 0.5 + 0.5 * n.y;
    float slopeSteepness = 1.0 - clamp(n.y, 0.0, 1.0);

    float exagBoost = clamp((uExaggeration - 1.0) * 0.45, 0.0, 1.0);
    float diffuseWeight = mix(0.42, 0.58, exagBoost);
    float baseAmbient = mix(0.62, 0.50, uIsNight);
    float lightFactor = baseAmbient + skyFill * 0.24 + ndotl * diffuseWeight;
    lightFactor *= (1.0 - slopeSteepness * 0.14);
    lightFactor *= mix(1.08, 1.0, uIsNight);

    // Subtle elevation-linked atmospheric crispness
    float ridgeLift = clamp(vWorldHeight * 0.012, 0.0, 0.05) * (1.0 - uIsNight * 0.5);
    vec3 litColor = baseColor * lightFactor + vec3(ridgeLift);

    // Anti-aliased fwidth() topographic isolines + every-4th major index contour
    float contourSteps = 16.0;
    float contourCoord = h * contourSteps;
    float fwMinor = max(fwidth(contourCoord), 1e-4);
    float distMinor = abs(fract(contourCoord - 0.5) - 0.5) / fwMinor;
    float minorMask = 1.0 - smoothstep(0.35, 1.45, distMinor);
    float antiMoireMinor = 1.0 - smoothstep(0.28, 0.62, fwMinor);

    float indexCoord = contourCoord * 0.25;
    float fwMajor = max(fwidth(indexCoord), 1e-4);
    float distMajor = abs(fract(indexCoord - 0.5) - 0.5) / fwMajor;
    float majorMask = 1.0 - smoothstep(0.40, 1.55, distMajor);
    float antiMoireMajor = 1.0 - smoothstep(0.24, 0.54, fwMajor);

    float minorOpacity = minorMask * antiMoireMinor * clamp(uContourAlpha * 1.8, 0.20, 0.62);
    float majorOpacity = majorMask * antiMoireMajor * clamp(uIndexContourAlpha * 1.65, 0.40, 0.85);

    litColor = mix(litColor, uContourColor, minorOpacity);
    litColor = mix(litColor, uIndexContourColor, majorOpacity);

    // Tactile SwissTopo slab chamfer outline along outer perimeter
    float rimMask = smoothstep(0.988, 1.0, vEdgeDist);
    litColor = mix(litColor, uIndexContourColor, rimMask * 0.30);

    gl_FragColor = vec4(litColor, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>

    // Distance atmospheric fade matched to output-space scene background
    float fogFactor = smoothstep(uFogNear, uFogFar, vViewDepth);
    vec3 fogOut = linearToOutputTexel(vec4(uFogColor, 1.0)).rgb;
    gl_FragColor.rgb = mix(gl_FragColor.rgb, fogOut, fogFactor * 0.72);
  }
`;

const SKIRT_VERTEX_SHADER = /* glsl */ `
  attribute float aIsTop;

  uniform float uExaggeration;
  uniform float uDatumHeight;

  varying float vHeightRatio;
  varying float vViewDepth;
  varying vec3 vWorldNormal;

  void main() {
    float topY = uDatumHeight + position.y * uExaggeration;
    float finalY = mix(0.0, topY, aIsTop);
    vec3 pos = vec3(position.x, finalY, position.z);

    vec4 worldPos = modelMatrix * vec4(pos, 1.0);
    vec4 mvPos = viewMatrix * worldPos;

    vHeightRatio = aIsTop;
    vViewDepth = -mvPos.z;
    vWorldNormal = normalize(mat3(modelMatrix) * normal);

    gl_Position = projectionMatrix * mvPos;
  }
`;

const SKIRT_FRAGMENT_SHADER = /* glsl */ `
  uniform vec3 uTopColor;
  uniform vec3 uBottomColor;
  uniform vec3 uStrataColor;
  uniform vec3 uFogColor;
  uniform float uFogNear;
  uniform float uFogFar;
  uniform vec3 uLightDir;

  varying float vHeightRatio;
  varying float vViewDepth;
  varying vec3 vWorldNormal;

  void main() {
    vec3 baseWall = mix(uBottomColor, uTopColor, smoothstep(0.0, 1.0, vHeightRatio));

    // Subtle geological strata bands across the diorama section wall
    float strataCoord = vHeightRatio * 5.0;
    float fwStrata = max(fwidth(strataCoord), 1e-4);
    float strataDist = abs(fract(strataCoord - 0.5) - 0.5) / fwStrata;
    float antiMoireStrata = 1.0 - smoothstep(0.25, 0.55, fwStrata);
    float strataLine = (1.0 - smoothstep(0.4, 1.4, strataDist)) * antiMoireStrata * 0.16;
    baseWall = mix(baseWall, uStrataColor, strataLine);

    float ndotl = max(dot(normalize(vWorldNormal), normalize(uLightDir)), 0.0);
    float cardShade = 0.62 + ndotl * 0.36;
    vec3 litWall = baseWall * cardShade;

    gl_FragColor = vec4(litWall, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>

    float fogFactor = smoothstep(uFogNear, uFogFar, vViewDepth);
    vec3 fogOut = linearToOutputTexel(vec4(uFogColor, 1.0)).rgb;
    gl_FragColor.rgb = mix(gl_FragColor.rgb, fogOut, fogFactor * 0.72);
  }
`;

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

function parseCssColor(raw: string, fallbackHex: string): ParsedCssColor {
  const trimmed = raw.trim();
  if (trimmed.startsWith('#')) {
    const clean = trimmed.slice(1);
    if (clean.length === 3) {
      const r = parseInt(clean[0] + clean[0], 16);
      const g = parseInt(clean[1] + clean[1], 16);
      const b = parseInt(clean[2] + clean[2], 16);
      if (!Number.isNaN(r) && !Number.isNaN(g) && !Number.isNaN(b)) {
        return {
          color: new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace),
          alpha: 1,
        };
      }
    } else if (clean.length === 6) {
      const r = parseInt(clean.slice(0, 2), 16);
      const g = parseInt(clean.slice(2, 4), 16);
      const b = parseInt(clean.slice(4, 6), 16);
      if (!Number.isNaN(r) && !Number.isNaN(g) && !Number.isNaN(b)) {
        return {
          color: new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace),
          alpha: 1,
        };
      }
    }
  }

  const rgbaMatch =
    /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*[,/]\s*([\d.]+))?\s*\)$/i.exec(
      trimmed,
    );
  if (rgbaMatch) {
    const r = THREE.MathUtils.clamp(Number(rgbaMatch[1]) / 255, 0, 1);
    const g = THREE.MathUtils.clamp(Number(rgbaMatch[2]) / 255, 0, 1);
    const b = THREE.MathUtils.clamp(Number(rgbaMatch[3]) / 255, 0, 1);
    const a = rgbaMatch[4] !== undefined ? THREE.MathUtils.clamp(Number(rgbaMatch[4]), 0, 1) : 1;
    if (Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b) && Number.isFinite(a)) {
      return {
        color: new THREE.Color().setRGB(r, g, b, THREE.SRGBColorSpace),
        alpha: a,
      };
    }
  }

  return parseCssColor(fallbackHex, '#808080');
}

function readReliefTheme(): ReliefThemePalette {
  const docEl = typeof document !== 'undefined' ? document.documentElement : null;
  const isNight = docEl?.getAttribute('data-theme') === 'night';
  const styles =
    docEl && typeof getComputedStyle === 'function' ? getComputedStyle(docEl) : null;

  const token = (name: string, fallback: string): string => {
    const value = styles?.getPropertyValue(name)?.trim();
    return value && value.length > 0 ? value : fallback;
  };

  const paperCss = token('--relief-paper', isNight ? '#0e1713' : '#eaece4');
  const paper = parseCssColor(paperCss, isNight ? '#0e1713' : '#eaece4').color;

  return {
    isNight,
    paper,
    paperCss,
    valley: parseCssColor(
      token('--relief-valley', isNight ? '#0b1410' : '#dce4d5'),
      isNight ? '#0b1410' : '#dce4d5',
    ).color,
    foothill: parseCssColor(
      token('--relief-foothill', isNight ? '#12211a' : '#cbd8c4'),
      isNight ? '#12211a' : '#cbd8c4',
    ).color,
    upland: parseCssColor(
      token('--relief-upland', isNight ? '#192920' : '#d8d3c2'),
      isNight ? '#192920' : '#d8d3c2',
    ).color,
    ridge: parseCssColor(
      token('--relief-ridge', isNight ? '#242b21' : '#eae3d3'),
      isNight ? '#242b21' : '#eae3d3',
    ).color,
    contourMinor: parseCssColor(
      token(
        '--relief-contour-minor',
        isNight ? 'rgba(102, 168, 138, 0.17)' : 'rgba(112, 82, 52, 0.22)',
      ),
      isNight ? '#66a88a' : '#705234',
    ),
    contourMajor: parseCssColor(
      token(
        '--relief-contour-major',
        isNight ? 'rgba(227, 149, 90, 0.38)' : 'rgba(94, 58, 28, 0.44)',
      ),
      isNight ? '#e3955a' : '#5e3a1c',
    ),
    hydro: parseCssColor(
      token(
        '--relief-hydro',
        isNight ? 'rgba(94, 180, 227, 0.24)' : 'rgba(11, 91, 133, 0.24)',
      ),
      isNight ? '#5eb4e3' : '#0b5b85',
    ),
    grid: parseCssColor(
      token(
        '--relief-grid',
        isNight ? 'rgba(84, 189, 156, 0.08)' : 'rgba(20, 83, 67, 0.07)',
      ),
      isNight ? '#54bd9c' : '#145343',
    ),
    crosshair: parseCssColor(
      token(
        '--relief-crosshair',
        isNight ? 'rgba(84, 189, 156, 0.24)' : 'rgba(20, 83, 67, 0.28)',
      ),
      isNight ? '#54bd9c' : '#145343',
    ),
    coverage: parseCssColor(
      token('--relief-coverage', isNight ? '#54bd9c' : '#145343'),
      isNight ? '#54bd9c' : '#145343',
    ).color,
    radius: parseCssColor(
      token('--relief-radius', isNight ? '#5eb4e3' : '#0b5b85'),
      isNight ? '#5eb4e3' : '#0b5b85',
    ).color,
    origin: parseCssColor(
      token('--relief-origin', isNight ? '#f08076' : '#a82e24'),
      isNight ? '#f08076' : '#a82e24',
    ).color,
    borderStrong: parseCssColor(
      token('--border-strong', isNight ? '#466052' : '#8c9c8d'),
      isNight ? '#466052' : '#8c9c8d',
    ).color,
    terrainColors: {
      hills_peaks: parseCssColor(
        token('--terrain-peaks', isNight ? '#e3955a' : '#9a481b'),
        isNight ? '#e3955a' : '#9a481b',
      ).color,
      rivers: parseCssColor(
        token('--terrain-rivers', isNight ? '#5eb4e3' : '#0b5b85'),
        isNight ? '#5eb4e3' : '#0b5b85',
      ).color,
      streams: parseCssColor(
        token('--terrain-streams', isNight ? '#4ec4e0' : '#167a99'),
        isNight ? '#4ec4e0' : '#167a99',
      ).color,
      lakes: parseCssColor(
        token('--terrain-lakes', isNight ? '#6bb9ea' : '#104975'),
        isNight ? '#6bb9ea' : '#104975',
      ).color,
      ponds: parseCssColor(
        token('--terrain-ponds', isNight ? '#68c5db' : '#267f9b'),
        isNight ? '#68c5db' : '#267f9b',
      ).color,
      springs: parseCssColor(
        token('--terrain-springs', isNight ? '#48c9b8' : '#0e746b'),
        isNight ? '#48c9b8' : '#0e746b',
      ).color,
      waterfalls: parseCssColor(
        token('--terrain-waterfalls', isNight ? '#62c4f2' : '#03679e'),
        isNight ? '#62c4f2' : '#03679e',
      ).color,
      forests: parseCssColor(
        token('--terrain-forests', isNight ? '#5ec789' : '#1b6942'),
        isNight ? '#5ec789' : '#1b6942',
      ).color,
      beaches: parseCssColor(
        token('--terrain-beaches', isNight ? '#e0b46a' : '#94662c'),
        isNight ? '#e0b46a' : '#94662c',
      ).color,
    },
  };
}

function hash2d(ix: number, iy: number): number {
  let h = Math.imul(ix, 374761393) + Math.imul(iy, 668265263);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

function quinticSmooth(t: number): number {
  return t * t * t * (t * (t * 6 - 15) + 10);
}

function valueNoise2d(x: number, y: number): number {
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const fx = quinticSmooth(x - ix);
  const fy = quinticSmooth(y - iy);

  const v00 = hash2d(ix, iy);
  const v10 = hash2d(ix + 1, iy);
  const v01 = hash2d(ix, iy + 1);
  const v11 = hash2d(ix + 1, iy + 1);

  const nx0 = v00 + (v10 - v00) * fx;
  const nx1 = v01 + (v11 - v01) * fx;
  return nx0 + (nx1 - nx0) * fy;
}

/**
 * Continuous Shivalik/foothill surface elevation field aligned with map.ts
 * Web Mercator relief continuity. Provides visual topographic orientation only.
 */
function terrainElevationAt(wx: number, wy: number): number {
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

function projectToEnuKm(
  lat: number,
  lon: number,
  centerLat: number,
  centerLon: number,
): { dxKm: number; dzKm: number } {
  const cosLat = Math.max(0.1, Math.cos(centerLat * DEG_TO_RAD));
  return {
    dxKm: (lon - centerLon) * KM_PER_DEG_LON_AT_EQUATOR * cosLat,
    dzKm: -(lat - centerLat) * KM_PER_DEG_LAT,
  };
}

function latLonToMercatorWorld(lat: number, lon: number): { wx: number; wy: number } {
  const clampedLat = THREE.MathUtils.clamp(lat, -85, 85);
  const sinLat = Math.sin(clampedLat * DEG_TO_RAD);
  const uNorm = (lon + 180) / 360;
  const vNorm = 0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI);
  return {
    wx: uNorm * MERCATOR_WORLD_SCALE,
    wy: vNorm * MERCATOR_WORLD_SCALE,
  };
}

function extractVerifiedElevationM(place: EnrichedPlace): PlaceElevationInfo | null {
  const topoEle = place.topographic?.context?.elevation_m;
  if (typeof topoEle === 'number' && Number.isFinite(topoEle)) {
    return {
      eleM: topoEle,
      source: place.topographic?.context?.elevation_source || 'OSM ele',
    };
  }

  const promEle = place.evidence?.prominence?.elevation_m;
  if (typeof promEle === 'number' && Number.isFinite(promEle)) {
    return { eleM: promEle, source: 'OSM ele' };
  }

  const rawTag = place.tags?.ele;
  if (typeof rawTag === 'string' && rawTag.trim().length > 0) {
    const clean = rawTag.trim().replace(/,/g, '');
    const match = /^(-?\d+(?:\.\d+)?)\s*(m|meter|meters|metre|metres|ft|feet)?$/i.exec(clean);
    if (match) {
      let val = Number(match[1]);
      const unit = match[2]?.toLowerCase();
      if (unit === 'ft' || unit === 'feet') {
        val *= 0.3048;
      }
      if (Number.isFinite(val) && val >= -450 && val <= 9000) {
        return { eleM: val, source: 'OSM ele' };
      }
    }
  }

  return null;
}

function formatCategoryLabel(category: string): string {
  return TERRAIN_CATEGORY_LABELS[category] ?? category.replace(/_/g, ' ');
}

function easeOutCubic(t: number): number {
  const inv = 1 - THREE.MathUtils.clamp(t, 0, 1);
  return 1 - inv * inv * inv;
}

class ProceduralSurfaceField {
  private readonly centerLat: number;
  private readonly centerLon: number;
  private readonly cosLat: number;
  private readonly spanKm: number;
  private readonly halfSpan: number;
  private readonly datumHeight: number;
  private readonly reliefAmplitude: number;
  private readonly peaks: PeakModulator[];
  private readonly hydros: HydroModulator[];
  private readonly rawMin: number;
  private readonly rawSpan: number;

  constructor(
    centerLat: number,
    centerLon: number,
    spanKm: number,
    places: readonly EnrichedPlace[],
    elevationsByPlaceId: Map<string, PlaceElevationInfo | null>,
  ) {
    this.centerLat = centerLat;
    this.centerLon = centerLon;
    this.cosLat = Math.max(0.1, Math.cos(centerLat * DEG_TO_RAD));
    this.spanKm = spanKm;
    this.halfSpan = spanKm * (SLAB_SPAN_MULTIPLIER * 0.5);
    this.datumHeight = spanKm * 0.045;
    this.reliefAmplitude = spanKm * 0.165;
    this.peaks = [];
    this.hydros = [];

    const validEles: number[] = [];
    for (const info of elevationsByPlaceId.values()) {
      if (info) validEles.push(info.eleM);
    }
    const minEle = validEles.length > 0 ? Math.min(...validEles) : 0;
    const maxEle = validEles.length > 0 ? Math.max(...validEles) : 0;
    const eleRange = Math.max(maxEle - minEle, 200);

    const sigmaPeak = Math.max(0.45, spanKm * 0.115);
    const sigmaHydro = Math.max(0.35, spanKm * 0.085);
    const peakSigmaSq2 = 2 * sigmaPeak * sigmaPeak;
    const hydroSigmaSq2 = 2 * sigmaHydro * sigmaHydro;

    for (const place of places) {
      if (!Number.isFinite(place.latitude) || !Number.isFinite(place.longitude)) continue;
      const { dxKm, dzKm } = projectToEnuKm(
        place.latitude,
        place.longitude,
        centerLat,
        centerLon,
      );
      if (Math.abs(dxKm) > this.halfSpan * 1.1 || Math.abs(dzKm) > this.halfSpan * 1.1) {
        continue;
      }

      if (place.terrain_category === 'hills_peaks') {
        const eleInfo = elevationsByPlaceId.get(place.id);
        const rank = eleInfo ? 0.45 + 0.55 * ((eleInfo.eleM - minEle) / eleRange) : 0.42;
        this.peaks.push({
          dxKm,
          dzKm,
          weight: 0.16 * rank,
          sigmaSq2: peakSigmaSq2,
        });
      } else if (HYDRO_CATEGORIES.has(place.terrain_category) || place.carto_style?.is_hydro) {
        this.hydros.push({
          dxKm,
          dzKm,
          depth: place.terrain_category === 'lakes' ? 0.11 : 0.085,
          sigmaSq2: hydroSigmaSq2,
        });
      }
    }

    // Measure continuous field dynamic range on a coarse pass so foothills stay balanced
    let minSample = Infinity;
    let maxSample = -Infinity;
    const probeSteps = 24;
    for (let r = 0; r <= probeSteps; r++) {
      const z = -this.halfSpan + (r / probeSteps) * (this.halfSpan * 2);
      for (let c = 0; c <= probeSteps; c++) {
        const x = -this.halfSpan + (c / probeSteps) * (this.halfSpan * 2);
        const raw = this.evaluateRawSignal(x, z).raw;
        if (raw < minSample) minSample = raw;
        if (raw > maxSample) maxSample = raw;
      }
    }

    this.rawMin = Number.isFinite(minSample) ? minSample : 0.2;
    const measuredSpan = Number.isFinite(maxSample) ? maxSample - this.rawMin : 0.3;
    this.rawSpan = Math.max(measuredSpan, 0.24);
  }

  getDatumHeight(): number {
    return this.datumHeight;
  }

  private evaluateRawSignal(dxKm: number, dzKm: number): { raw: number; hydroMask: number } {
    const lat = this.centerLat - dzKm / KM_PER_DEG_LAT;
    const lon = this.centerLon + dxKm / (KM_PER_DEG_LON_AT_EQUATOR * this.cosLat);
    const { wx, wy } = latLonToMercatorWorld(lat, lon);

    let signal = terrainElevationAt(wx, wy);

    // Subtle foothill micro-undulation for tight radii (< 12 km) while preserving map continuity
    if (this.spanKm < 14) {
      const microWeight = THREE.MathUtils.clamp((14 - this.spanKm) / 14, 0, 1) * 0.18;
      const micro = terrainElevationAt(wx * 2.3 + 4.1, wy * 2.3 - 3.7);
      signal = signal * (1 - microWeight) + micro * microWeight;
    }

    let uplift = 0;
    for (let i = 0; i < this.peaks.length; i++) {
      const p = this.peaks[i];
      const ddx = dxKm - p.dxKm;
      const ddz = dzKm - p.dzKm;
      const distSq = ddx * ddx + ddz * ddz;
      if (distSq < p.sigmaSq2 * 4.5) {
        uplift += p.weight * Math.exp(-distSq / p.sigmaSq2);
      }
    }
    // Cap blended uplift so distant clusters remain natural foothills
    signal += Math.min(uplift, 0.24);

    let hydroCarve = 0;
    let hydroMask = 0;
    for (let i = 0; i < this.hydros.length; i++) {
      const h = this.hydros[i];
      const ddx = dxKm - h.dxKm;
      const ddz = dzKm - h.dzKm;
      const distSq = ddx * ddx + ddz * ddz;
      if (distSq < h.sigmaSq2 * 4.5) {
        const g = Math.exp(-distSq / h.sigmaSq2);
        hydroCarve += h.depth * g;
        hydroMask = Math.max(hydroMask, g);
      }
    }
    signal -= Math.min(hydroCarve, 0.14);

    return {
      raw: signal,
      hydroMask: THREE.MathUtils.clamp(hydroMask, 0, 1),
    };
  }

  sampleAt(dxKm: number, dzKm: number): SurfaceSample {
    const { raw, hydroMask } = this.evaluateRawSignal(dxKm, dzKm);
    const elevNorm = THREE.MathUtils.clamp((raw - this.rawMin) / this.rawSpan, 0.02, 1.0);
    return {
      elevNorm,
      baseReliefY: elevNorm * this.reliefAmplitude,
      hydroMask,
    };
  }
}

export class Terrain3DController {
  private readonly host: HTMLElement;
  private readonly onPlaceSelect: (placeId: string) => void;
  private readonly onPresetChange?: (preset: CameraPreset) => void;

  private initialized = false;
  private disposed = false;
  private webglSupported: boolean;
  private isActive = false;
  private exaggeration = 1.8;
  private currentPreset: CameraPreset = 'overview';
  private reducedMotion = false;

  private sceneParams: Terrain3DSceneParams | null = null;
  private selectedPlaceId: string | null = null;
  private hoveredPlaceId: string | null = null;

  private renderer: THREE.WebGLRenderer | null = null;
  private scene: THREE.Scene | null = null;
  private camera: THREE.PerspectiveCamera | null = null;
  private controls: OrbitControls | null = null;
  private timer: THREE.Timer | null = null;
  private resizeObserver: ResizeObserver | null = null;

  private hemiLight: THREE.HemisphereLight | null = null;
  private keyLight: THREE.DirectionalLight | null = null;
  private fillLight: THREE.DirectionalLight | null = null;

  private sceneRoot: THREE.Group | null = null;
  private coverageGroup: THREE.Group | null = null;
  private showCoverage = true;
  private terrainMaterial: THREE.ShaderMaterial | null = null;
  private skirtMaterial: THREE.ShaderMaterial | null = null;
  private datumGridMaterial: THREE.LineBasicMaterial | null = null;
  private datumFrameMaterial: THREE.LineBasicMaterial | null = null;
  private radiusLineMaterial: THREE.LineDashedMaterial | null = null;
  private coverageLineMaterial: THREE.LineDashedMaterial | null = null;
  private coverageBracketMaterial: THREE.LineBasicMaterial | null = null;
  private originColumnMaterial: THREE.MeshStandardMaterial | null = null;
  private originPulseMaterial: THREE.MeshBasicMaterial | null = null;
  private compassAccentMaterial: THREE.MeshStandardMaterial | null = null;
  private compassTickMaterial: THREE.LineBasicMaterial | null = null;

  private originGroup: THREE.Group | null = null;
  private originBaseReliefY = 0;
  private originPulseMesh: THREE.Mesh | null = null;

  private drapedLines: DrapedLineEntry[] = [];
  private beacons: BeaconEntry[] = [];
  private beaconById = new Map<string, BeaconEntry>();
  private pickTargets: THREE.Mesh[] = [];

  private sceneGeometries = new Set<THREE.BufferGeometry>();
  private sceneMaterials = new Set<THREE.Material>();

  private surfaceField: ProceduralSurfaceField | null = null;
  private currentSpanKm = 10;
  private currentDatumHeight = 0.45;
  private currentLightDir = new THREE.Vector3(-0.62, 0.58, -0.53).normalize();

  private cameraTransition: CameraTransition | null = null;
  private readonly raycaster = new THREE.Raycaster();
  private readonly pointerNdc = new THREE.Vector2();
  private readonly projVec = new THREE.Vector3();
  private pointerDownPos: { x: number; y: number } | null = null;
  private lastCalloutX = Number.NaN;
  private lastCalloutY = Number.NaN;

  private calloutEl: HTMLDivElement | null = null;
  private disclosureEl: HTMLDivElement | null = null;
  private fallbackEl: HTMLDivElement | null = null;
  private motionMediaQuery: MediaQueryList | null = null;

  private readonly boundVisibilityChange = (): void => {
    this.handleVisibilityChange();
  };

  private readonly boundMotionChange = (event: MediaQueryListEvent): void => {
    this.reducedMotion = event.matches;
    if (this.controls) {
      this.controls.enableDamping = !this.reducedMotion;
    }
    if (this.reducedMotion && this.cameraTransition) {
      this.snapCameraTransition();
    }
    this.syncAnimationLoop();
  };

  private readonly boundPointerDown = (event: PointerEvent): void => {
    this.pointerDownPos = { x: event.clientX, y: event.clientY };
  };

  private readonly boundPointerMove = (event: PointerEvent): void => {
    this.handlePointerMove(event);
  };

  private readonly boundPointerUp = (event: PointerEvent): void => {
    this.handlePointerUp(event);
  };

  private readonly boundPointerLeave = (): void => {
    if (this.hoveredPlaceId !== null) {
      this.hoveredPlaceId = null;
      this.updateBeaconVisualStates();
      this.updateCalloutContent();
      this.requestSingleRender();
    }
    if (this.renderer) {
      this.renderer.domElement.style.cursor = 'grab';
    }
  };

  private readonly boundControlsStart = (): void => {
    this.cameraTransition = null;
    if (this.renderer && this.hoveredPlaceId === null) {
      this.renderer.domElement.style.cursor = 'grabbing';
    }
  };

  private readonly boundControlsEnd = (): void => {
    if (this.renderer) {
      this.renderer.domElement.style.cursor = this.hoveredPlaceId ? 'pointer' : 'grab';
    }
  };

  private readonly boundControlsChange = (): void => {
    if (this.reducedMotion) {
      this.renderOnce();
    } else {
      this.updateCalloutScreenPosition();
    }
  };

  private readonly boundContextLost = (event: Event): void => {
    event.preventDefault();
    this.pauseLoop();
  };

  private readonly boundContextRestored = (): void => {
    this.syncAnimationLoop();
    this.renderOnce();
  };

  private readonly boundAnimateFrame = (timestamp: number): void => {
    this.tickFrame(timestamp);
  };

  private readonly boundKeyDown = (event: KeyboardEvent): void => {
    this.handleKeyDown(event);
  };

  constructor(
    host: HTMLElement,
    onPlaceSelect: (placeId: string) => void,
    onPresetChange?: (preset: CameraPreset) => void,
  ) {
    this.host = host;
    this.onPlaceSelect = onPlaceSelect;
    this.onPresetChange = onPresetChange;
    this.webglSupported =
      typeof WebGL2RenderingContext !== 'undefined' ||
      typeof WebGLRenderingContext !== 'undefined';

    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      this.motionMediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
      this.reducedMotion = this.motionMediaQuery.matches;
    }
  }

  setActive(active: boolean): void {
    if (this.disposed) return;
    this.isActive = active;

    if (!active) {
      this.cameraTransition = null;
      this.pauseLoop();
      if (this.calloutEl) {
        this.calloutEl.hidden = true;
      }
      return;
    }

    if (!this.initialized) {
      this.initializeStage();
    }

    if (!this.webglSupported) {
      this.renderWebglFallbackCard();
      return;
    }

    this.handleResize();
    this.syncAnimationLoop();
    this.renderOnce();
  }

  renderSearchScene(params: Terrain3DSceneParams): void {
    if (this.disposed) return;

    this.sceneParams = {
      ...params,
      coverageBbox: params.coverageBbox ?? null,
      places: [...params.places],
    };
    this.selectedPlaceId = null;
    this.hoveredPlaceId = null;
    this.cameraTransition = null;

    if (!this.initialized) return;

    if (!this.webglSupported) {
      this.renderWebglFallbackCard();
      return;
    }

    this.rebuildSceneContent();
    this.applyCameraPreset(this.currentPreset, false);
    this.updateCalloutContent();
    this.renderOnce();
  }

  setCameraPreset(preset: CameraPreset): void {
    if (this.disposed) return;
    this.currentPreset = preset;

    if (!this.initialized || !this.webglSupported) return;
    this.applyCameraPreset(preset, this.isActive && !this.reducedMotion);
    this.renderOnce();
  }

  selectPlace(placeId: string | null, flyTo = true): void {
    if (this.disposed) return;
    this.selectedPlaceId = placeId;

    if (!this.initialized || !this.webglSupported) return;

    this.updateBeaconVisualStates();
    this.updateCalloutContent();

    if (flyTo && placeId) {
      const entry = this.beaconById.get(placeId);
      if (entry && this.camera && this.controls) {
        const targetPos = entry.topWorldPos.clone();
        targetPos.y = Math.max(this.currentDatumHeight, entry.topWorldPos.y * 0.72);

        const currentOffset = this.camera.position.clone().sub(this.controls.target);
        const horizLen = Math.hypot(currentOffset.x, currentOffset.z);
        const dirX = horizLen > 1e-4 ? currentOffset.x / horizLen : 0.55;
        const dirZ = horizLen > 1e-4 ? currentOffset.z / horizLen : 0.83;

        const desiredDist = THREE.MathUtils.clamp(
          this.currentSpanKm * 0.58,
          1.8,
          Math.max(4, this.currentSpanKm * 1.1),
        );
        const horizDist = desiredDist * 0.82;
        const vertDist = Math.max(desiredDist * 0.52, horizDist * 0.42);

        const toPos = new THREE.Vector3(
          targetPos.x + dirX * horizDist,
          targetPos.y + vertDist,
          targetPos.z + dirZ * horizDist,
        );

        this.startOrSnapCameraTransition(
          toPos,
          targetPos,
          this.isActive && !this.reducedMotion,
        );
      }
    }

    this.renderOnce();
  }

  setReliefExaggeration(scale: number): void {
    if (this.disposed || !Number.isFinite(scale)) return;
    this.exaggeration = THREE.MathUtils.clamp(scale, 0.5, 4.0);

    if (!this.initialized || !this.webglSupported) return;

    if (this.terrainMaterial) {
      this.terrainMaterial.uniforms.uExaggeration.value = this.exaggeration;
    }
    if (this.skirtMaterial) {
      this.skirtMaterial.uniforms.uExaggeration.value = this.exaggeration;
    }

    this.updateOverlayHeightsForExaggeration();
    this.updateBeaconHeightsForExaggeration();
    this.updateCalloutScreenPosition();
    this.renderOnce();
  }

  refreshTheme(): void {
    if (this.disposed || !this.initialized) return;

    if (!this.webglSupported) {
      this.renderWebglFallbackCard();
      return;
    }

    const palette = readReliefTheme();
    this.applyThemeToScene(palette);
    this.updateCalloutContent();
    this.renderOnce();
  }

  setCoverageVisible(show: boolean): void {
    this.showCoverage = show;
    if (this.coverageGroup) {
      this.coverageGroup.visible = show;
      this.renderOnce();
    }
  }

  zoomStep(factor: number): void {
    if (this.disposed || !this.camera || !this.controls || !Number.isFinite(factor)) return;
    this.cameraTransition = null;
    const offset = this.camera.position.clone().sub(this.controls.target);
    const currentDist = Math.max(0.1, offset.length());
    const minDist = Math.max(1.2, this.currentSpanKm * 0.28);
    const maxDist = Math.max(8, this.currentSpanKm * 4.0);
    const nextDist = THREE.MathUtils.clamp(currentDist * factor, minDist, maxDist);
    offset.setLength(nextDist);
    this.camera.position.copy(this.controls.target).add(offset);
    this.controls.update();
    this.updateCalloutScreenPosition();
    this.renderOnce();
  }

  orbitStep(deltaAzimuthRad: number, deltaPolarRad = 0): void {
    if (this.disposed || !this.camera || !this.controls) return;
    this.cameraTransition = null;
    const offset = this.camera.position.clone().sub(this.controls.target);
    const spherical = new THREE.Spherical().setFromVector3(offset);
    spherical.theta += deltaAzimuthRad;
    spherical.phi = THREE.MathUtils.clamp(spherical.phi + deltaPolarRad, 0.16, Math.PI * 0.43);
    offset.setFromSpherical(spherical);
    this.camera.position.copy(this.controls.target).add(offset);
    this.controls.update();
    this.updateCalloutScreenPosition();
    this.renderOnce();
  }

  panStep(rightKm: number, forwardKm: number): void {
    if (this.disposed || !this.camera || !this.controls) return;
    this.cameraTransition = null;
    const forward = new THREE.Vector3();
    this.camera.getWorldDirection(forward);
    forward.y = 0;
    if (forward.lengthSq() < 1e-5) {
      forward.set(0, 0, -1);
    } else {
      forward.normalize();
    }
    const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
    const delta = new THREE.Vector3()
      .addScaledVector(right, rightKm)
      .addScaledVector(forward, forwardKm);
    const limit = this.currentSpanKm * 0.9;
    this.controls.target.x = THREE.MathUtils.clamp(this.controls.target.x + delta.x, -limit, limit);
    this.controls.target.z = THREE.MathUtils.clamp(this.controls.target.z + delta.z, -limit, limit);
    this.camera.position.add(delta);
    this.controls.update();
    this.updateCalloutScreenPosition();
    this.renderOnce();
  }

  getDiagnostics(): Terrain3DDiagnostics {
    const places = this.sceneParams?.places ?? [];
    let peakCount = 0;
    for (let i = 0; i < places.length; i++) {
      if (places[i].terrain_category === 'hills_peaks') {
        peakCount++;
      }
    }

    return {
      webglSupported: this.webglSupported,
      isActive: this.isActive,
      placeCount: places.length,
      peakCount,
      exaggeration: this.exaggeration,
      preset: this.currentPreset,
    };
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.isActive = false;
    this.cameraTransition = null;

    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.boundVisibilityChange);
    }
    if (this.motionMediaQuery && typeof this.motionMediaQuery.removeEventListener === 'function') {
      this.motionMediaQuery.removeEventListener('change', this.boundMotionChange);
    }

    this.resizeObserver?.disconnect();
    this.resizeObserver = null;

    if (this.controls) {
      this.controls.removeEventListener('start', this.boundControlsStart);
      this.controls.removeEventListener('end', this.boundControlsEnd);
      this.controls.removeEventListener('change', this.boundControlsChange);
      this.controls.dispose();
      this.controls = null;
    }

    if (this.timer) {
      this.timer.dispose();
      this.timer = null;
    }

    this.clearSceneDisposables();

    if (this.renderer) {
      const canvas = this.renderer.domElement;
      canvas.removeEventListener('keydown', this.boundKeyDown);
      canvas.removeEventListener('pointerdown', this.boundPointerDown);
      canvas.removeEventListener('pointermove', this.boundPointerMove);
      canvas.removeEventListener('pointerup', this.boundPointerUp);
      canvas.removeEventListener('pointerleave', this.boundPointerLeave);
      canvas.removeEventListener('webglcontextlost', this.boundContextLost);
      canvas.removeEventListener('webglcontextrestored', this.boundContextRestored);

      this.renderer.setAnimationLoop(null);
      try {
        this.renderer.forceContextLoss();
      } catch {
        // Ignore environments without live WebGL context loss support
      }
      this.renderer.dispose();
      canvas.remove();
      this.renderer = null;
    }

    this.calloutEl?.remove();
    this.calloutEl = null;
    this.disclosureEl?.remove();
    this.disclosureEl = null;
    this.fallbackEl?.remove();
    this.fallbackEl = null;

    this.scene?.clear();
    this.scene = null;
    this.camera = null;
    this.sceneRoot = null;
  }

  private initializeStage(): void {
    this.initialized = true;
    this.ensureHostPositioning();

    const { width, height } = this.measureHostSize();

    try {
      const renderer = new THREE.WebGLRenderer({
        antialias: true,
        powerPreference: 'high-performance',
      });

      const dpr =
        typeof window !== 'undefined' ? Math.min(window.devicePixelRatio || 1, 2) : 1;
      renderer.setPixelRatio(dpr);
      renderer.setSize(width, height, false);
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1.0;
      renderer.outputColorSpace = THREE.SRGBColorSpace;

      const canvas = renderer.domElement;
      canvas.className = 'terrain3d-canvas atlas-relief-canvas';
      canvas.tabIndex = 0;
      canvas.setAttribute('role', 'application');
      canvas.setAttribute(
        'aria-label',
        '3D topographic relief map. Use arrow keys to orbit, Shift plus arrow keys to pan, plus and minus to zoom, 1 for oblique, 2 for overhead, 0 to reset view.',
      );
      canvas.style.width = '100%';
      canvas.style.height = '100%';
      canvas.style.display = 'block';
      canvas.style.cursor = 'grab';
      canvas.style.touchAction = 'none';

      this.host.appendChild(canvas);
      this.renderer = renderer;
      this.webglSupported = true;
    } catch {
      this.webglSupported = false;
      this.renderWebglFallbackCard();
      return;
    }

    const scene = new THREE.Scene();
    this.scene = scene;

    const camera = new THREE.PerspectiveCamera(44, width / height, 0.2, 450);
    camera.position.set(8.5, 9.2, 14.5);
    this.camera = camera;

    const controls = new OrbitControls(camera, this.renderer.domElement);
    controls.enableDamping = !this.reducedMotion;
    controls.dampingFactor = 0.06;
    controls.minPolarAngle = 0.14;
    controls.maxPolarAngle = Math.PI * 0.44;
    controls.screenSpacePanning = false;
    controls.zoomToCursor = true;
    controls.addEventListener('start', this.boundControlsStart);
    controls.addEventListener('end', this.boundControlsEnd);
    controls.addEventListener('change', this.boundControlsChange);
    this.controls = controls;

    this.raycaster.layers.set(1);

    const timer = new THREE.Timer();
    if (typeof document !== 'undefined') {
      timer.connect(document);
      document.addEventListener('visibilitychange', this.boundVisibilityChange);
    }
    this.timer = timer;

    if (this.motionMediaQuery && typeof this.motionMediaQuery.addEventListener === 'function') {
      this.motionMediaQuery.addEventListener('change', this.boundMotionChange);
    }

    const canvas = this.renderer.domElement;
    canvas.addEventListener('keydown', this.boundKeyDown);
    canvas.addEventListener('pointerdown', this.boundPointerDown);
    canvas.addEventListener('pointermove', this.boundPointerMove);
    canvas.addEventListener('pointerup', this.boundPointerUp);
    canvas.addEventListener('pointerleave', this.boundPointerLeave);
    canvas.addEventListener('webglcontextlost', this.boundContextLost);
    canvas.addEventListener('webglcontextrestored', this.boundContextRestored);

    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this.handleResize());
      this.resizeObserver.observe(this.host);
    }

    this.setupLights();

    const sceneRoot = new THREE.Group();
    sceneRoot.name = 'terrain3d-scene-root';
    scene.add(sceneRoot);
    this.sceneRoot = sceneRoot;

    this.createOverlayElements();

    const palette = readReliefTheme();
    this.applyThemeToScene(palette);

    if (this.sceneParams) {
      this.rebuildSceneContent();
      this.applyCameraPreset(this.currentPreset, false);
      this.updateCalloutContent();
    } else {
      this.applyCameraPreset(this.currentPreset, false);
    }
  }

  private ensureHostPositioning(): void {
    const computed =
      typeof getComputedStyle === 'function' ? getComputedStyle(this.host) : null;
    if (computed && computed.position === 'static') {
      this.host.style.position = 'relative';
    }
    if (!this.host.style.overflow) {
      this.host.style.overflow = 'hidden';
    }
  }

  private measureHostSize(): { width: number; height: number } {
    const rect =
      typeof this.host.getBoundingClientRect === 'function'
        ? this.host.getBoundingClientRect()
        : { width: 0, height: 0 };
    const width = Math.max(1, Math.floor(this.host.clientWidth || rect.width || 640));
    const height = Math.max(1, Math.floor(this.host.clientHeight || rect.height || 420));
    return { width, height };
  }

  private setupLights(): void {
    if (!this.scene) return;

    const hemi = new THREE.HemisphereLight(0xf6f8f4, 0x8f9d90, 1.15);
    const key = new THREE.DirectionalLight(0xfff9ef, 1.75);
    key.position.copy(this.currentLightDir).multiplyScalar(32);

    const fill = new THREE.DirectionalLight(0xcbe2ef, 0.55);
    fill.position.set(16, 12, 20);

    this.scene.add(hemi, key, fill);
    this.hemiLight = hemi;
    this.keyLight = key;
    this.fillLight = fill;
  }

  private createOverlayElements(): void {
    if (typeof document === 'undefined') return;

    const callout = document.createElement('div');
    callout.className = 'terrain3d-callout';
    callout.hidden = true;
    callout.setAttribute('role', 'status');
    callout.setAttribute('aria-live', 'polite');
    callout.style.position = 'absolute';
    callout.style.left = '0';
    callout.style.top = '0';
    callout.style.zIndex = '12';
    callout.style.pointerEvents = 'none';
    callout.style.maxWidth = '248px';
    callout.style.padding = '8px 11px';
    callout.style.borderRadius = '8px';
    callout.style.backgroundColor = 'var(--glass-surface-strong, rgba(250, 251, 248, 0.94))';
    callout.style.border = '1px solid var(--border-strong, #8c9c8d)';
    callout.style.boxShadow = 'var(--shadow-hud, 0 8px 24px rgba(16, 26, 20, 0.14))';
    callout.style.color = 'var(--ink-primary, #141f19)';
    callout.style.fontFamily = "var(--font-body, 'Source Sans 3', sans-serif)";
    callout.style.fontSize = '12px';
    callout.style.lineHeight = '1.35';
    callout.style.backdropFilter = 'blur(10px)';
    callout.style.transform = 'translate(-50%, calc(-100% - 14px))';
    this.host.appendChild(callout);
    this.calloutEl = callout;

    const disclosure = document.createElement('div');
    disclosure.className = 'terrain3d-disclosure';
    disclosure.textContent = DISCLOSURE_TEXT;
    this.host.appendChild(disclosure);
    this.disclosureEl = disclosure;
  }

  private renderWebglFallbackCard(): void {
    if (typeof document === 'undefined') return;
    this.ensureHostPositioning();

    if (!this.fallbackEl) {
      const card = document.createElement('div');
      card.className = 'terrain3d-fallback';
      card.setAttribute('role', 'region');
      card.setAttribute('aria-label', '3D relief stage fallback');
      card.style.position = 'absolute';
      card.style.inset = '24px';
      card.style.display = 'flex';
      card.style.flexDirection = 'column';
      card.style.alignItems = 'center';
      card.style.justifyContent = 'center';
      card.style.textAlign = 'center';
      card.style.padding = '24px';
      card.style.borderRadius = '12px';
      card.style.backgroundColor = 'var(--bg-surface, #fafbf8)';
      card.style.border = '1px solid var(--border-subtle, #cbd3c7)';
      card.style.color = 'var(--ink-primary, #141f19)';
      card.style.fontFamily = "var(--font-body, 'Source Sans 3', sans-serif)";
      card.style.boxShadow = 'var(--shadow-hud, 0 8px 28px rgba(16, 26, 20, 0.12))';
      this.host.appendChild(card);
      this.fallbackEl = card;
    }

    const diag = this.getDiagnostics();
    const labelHtml = this.sceneParams?.centerLabel
      ? `<p style="margin:0 0 8px;color:var(--ink-secondary,#3a4b42);font-size:13px;">Active query: <strong>${escapeHtml(this.sceneParams.centerLabel)}</strong> (${diag.placeCount} places · ${diag.peakCount} peaks)</p>`
      : '';

    this.fallbackEl.innerHTML = `
      <div style="max-width:440px;">
        <div style="font-family:var(--font-display,'Newsreader',serif);font-size:19px;font-weight:600;margin-bottom:8px;">
          3D Relief Stage Unavailable
        </div>
        <p style="margin:0 0 10px;color:var(--ink-secondary,#3a4b42);font-size:14px;line-height:1.5;">
          Hardware or software WebGL rendering is unavailable in this browser session. Switch back to the 2D Atlas Map or inspect the verified candidate ledger and ridge profile dock.
        </p>
        ${labelHtml}
        <div style="margin-top:8px;font-size:11px;color:var(--ink-muted,#57685e);">
          ${escapeHtml(DISCLOSURE_TEXT)}
        </div>
      </div>
    `;
  }

  private clearSceneDisposables(): void {
    this.drapedLines = [];
    this.beacons = [];
    this.beaconById.clear();
    this.pickTargets = [];
    this.coverageGroup = null;
    this.originGroup = null;
    this.originPulseMesh = null;
    this.terrainMaterial = null;
    this.skirtMaterial = null;
    this.datumGridMaterial = null;
    this.datumFrameMaterial = null;
    this.radiusLineMaterial = null;
    this.coverageLineMaterial = null;
    this.coverageBracketMaterial = null;
    this.originColumnMaterial = null;
    this.originPulseMaterial = null;
    this.compassAccentMaterial = null;
    this.compassTickMaterial = null;

    if (this.sceneRoot) {
      this.sceneRoot.clear();
    }

    for (const geo of this.sceneGeometries) {
      geo.dispose();
    }
    this.sceneGeometries.clear();

    for (const mat of this.sceneMaterials) {
      for (const value of Object.values(mat)) {
        if (value && typeof value === 'object' && 'isTexture' in value && (value as THREE.Texture).isTexture) {
          (value as THREE.Texture).dispose();
        }
      }
      mat.dispose();
    }
    this.sceneMaterials.clear();
  }

  private trackGeometry<T extends THREE.BufferGeometry>(geo: T): T {
    this.sceneGeometries.add(geo);
    return geo;
  }

  private trackMaterial<T extends THREE.Material>(mat: T): T {
    this.sceneMaterials.add(mat);
    return mat;
  }

  private rebuildSceneContent(): void {
    if (!this.sceneRoot || !this.sceneParams) return;

    this.clearSceneDisposables();

    const params = this.sceneParams;
    const safeRadiusKm =
      Number.isFinite(params.radiusKm) && params.radiusKm > 0 ? params.radiusKm : 10;
    const spanKm = Math.max(2, safeRadiusKm);
    const halfSpan = spanKm * (SLAB_SPAN_MULTIPLIER * 0.5);
    this.currentSpanKm = spanKm;

    const palette = readReliefTheme();
    const elevationsByPlaceId = new Map<string, PlaceElevationInfo | null>();
    for (const place of params.places) {
      elevationsByPlaceId.set(place.id, extractVerifiedElevationM(place));
    }

    const field = new ProceduralSurfaceField(
      params.centerLat,
      params.centerLon,
      spanKm,
      params.places,
      elevationsByPlaceId,
    );
    this.surfaceField = field;
    this.currentDatumHeight = field.getDatumHeight();

    const fogNear = spanKm * 3.1;
    const fogFar = spanKm * 6.8;

    // Update camera & controls bounds cleanly to the metric scene extent
    if (this.camera && this.controls) {
      this.camera.far = Math.max(450, spanKm * 18);
      this.camera.updateProjectionMatrix();
      this.controls.minDistance = Math.max(0.8, spanKm * 0.25);
      this.controls.maxDistance = spanKm * 4.2;
      if (this.keyLight) {
        this.keyLight.position.copy(this.currentLightDir).multiplyScalar(spanKm * 3.2);
      }
    }

    // 1. Terrain slab + perimeter skirt + datum coordinate plate
    this.buildTerrainSlab(field, spanKm, halfSpan, fogNear, fogFar, palette);
    this.buildDatumPlate(halfSpan, palette);

    // 2. Context overlays: Search Origin, Search Radius Ring, North Chevron, Coverage Box
    this.buildOriginBeacon(field, spanKm, palette);
    this.buildSearchRadiusRing(field, safeRadiusKm, spanKm, palette);
    this.buildNorthCompassTick(field, safeRadiusKm, spanKm, palette);
    if (params.coverageBbox) {
      this.buildCoveragePerimeter(
        params.coverageBbox,
        params.centerLat,
        params.centerLon,
        halfSpan,
        spanKm,
        field,
        palette,
      );
    }

    // 3. Calibrated place beacons
    this.buildPlaceBeacons(
      params,
      spanKm,
      halfSpan,
      field,
      elevationsByPlaceId,
      palette,
    );

    this.applyThemeToScene(palette);
  }

  private buildTerrainSlab(
    field: ProceduralSurfaceField,
    spanKm: number,
    halfSpan: number,
    fogNear: number,
    fogFar: number,
    palette: ReliefThemePalette,
  ): void {
    if (!this.sceneRoot) return;

    const slabWidth = spanKm * SLAB_SPAN_MULTIPLIER;
    const geo = this.trackGeometry(
      new THREE.PlaneGeometry(slabWidth, slabWidth, TERRAIN_SEGMENTS, TERRAIN_SEGMENTS),
    );
    geo.rotateX(-Math.PI / 2);

    const stride = TERRAIN_SEGMENTS + 1;
    const count = stride * stride;
    const posAttr = geo.attributes.position as THREE.BufferAttribute;
    const normalAttr = geo.attributes.normal as THREE.BufferAttribute;

    const baseHeights = new Float32Array(count);
    const elevNormAttr = new Float32Array(count);
    const hydroAttr = new Float32Array(count);

    for (let i = 0; i < count; i++) {
      const x = posAttr.getX(i);
      const z = posAttr.getZ(i);
      const sample = field.sampleAt(x, z);
      baseHeights[i] = sample.baseReliefY;
      elevNormAttr[i] = sample.elevNorm;
      hydroAttr[i] = sample.hydroMask;
      posAttr.setY(i, sample.baseReliefY);
    }

    // Central-difference surface normals at exaggeration = 1.0 (shader scales cleanly)
    const step = slabWidth / TERRAIN_SEGMENTS;
    for (let r = 0; r <= TERRAIN_SEGMENTS; r++) {
      const rUp = Math.max(0, r - 1);
      const rDown = Math.min(TERRAIN_SEGMENTS, r + 1);
      const dzSpan = (rDown - rUp) * step;

      for (let c = 0; c <= TERRAIN_SEGMENTS; c++) {
        const cLeft = Math.max(0, c - 1);
        const cRight = Math.min(TERRAIN_SEGMENTS, c + 1);
        const dxSpan = (cRight - cLeft) * step;

        const idx = r * stride + c;
        const hL = baseHeights[r * stride + cLeft];
        const hR = baseHeights[r * stride + cRight];
        const hU = baseHeights[rUp * stride + c];
        const hD = baseHeights[rDown * stride + c];

        const dhdx = (hR - hL) / dxSpan;
        const dhdz = (hD - hU) / dzSpan;
        const invLen = 1 / Math.hypot(-dhdx, 1, -dhdz);
        normalAttr.setXYZ(idx, -dhdx * invLen, invLen, -dhdz * invLen);
      }
    }

    posAttr.needsUpdate = true;
    normalAttr.needsUpdate = true;
    geo.setAttribute('aElevNorm', new THREE.BufferAttribute(elevNormAttr, 1));
    geo.setAttribute('aHydro', new THREE.BufferAttribute(hydroAttr, 1));
    geo.computeBoundingBox();
    geo.computeBoundingSphere();

    const terrainMat = this.trackMaterial(
      new THREE.ShaderMaterial({
        uniforms: {
          uValleyColor: { value: palette.valley.clone() },
          uFoothillColor: { value: palette.foothill.clone() },
          uUplandColor: { value: palette.upland.clone() },
          uRidgeColor: { value: palette.ridge.clone() },
          uContourColor: { value: palette.contourMinor.color.clone() },
          uIndexContourColor: { value: palette.contourMajor.color.clone() },
          uContourAlpha: { value: palette.contourMinor.alpha },
          uIndexContourAlpha: { value: palette.contourMajor.alpha },
          uWaterTint: { value: palette.hydro.color.clone() },
          uWaterAlpha: { value: palette.hydro.alpha },
          uFogColor: { value: palette.paper.clone() },
          uFogNear: { value: fogNear },
          uFogFar: { value: fogFar },
          uExaggeration: { value: this.exaggeration },
          uDatumHeight: { value: this.currentDatumHeight },
          uHalfSpan: { value: halfSpan },
          uLightDir: { value: this.currentLightDir.clone() },
          uIsNight: { value: palette.isNight ? 1.0 : 0.0 },
        },
        vertexShader: TERRAIN_VERTEX_SHADER,
        fragmentShader: TERRAIN_FRAGMENT_SHADER,
      }),
    );

    const terrainMesh = new THREE.Mesh(geo, terrainMat);
    terrainMesh.name = 'terrain3d-surface';
    terrainMesh.frustumCulled = false;
    this.sceneRoot.add(terrainMesh);
    this.terrainMaterial = terrainMat;

    // Build perimeter diorama skirt locked identically to surface perimeter vertices
    const skirtPositions: number[] = [];
    const skirtNormals: number[] = [];
    const skirtIsTop: number[] = [];
    const skirtIndices: number[] = [];

    const appendEdgeWall = (
      sampleIndex: (i: number) => number,
      nx: number,
      nz: number,
      flipWinding: boolean,
    ): void => {
      const baseVertexOffset = skirtPositions.length / 3;
      for (let i = 0; i <= TERRAIN_SEGMENTS; i++) {
        const idx = sampleIndex(i);
        const vx = posAttr.getX(idx);
        const vy = baseHeights[idx];
        const vz = posAttr.getZ(idx);

        // Top vertex (aIsTop = 1.0)
        skirtPositions.push(vx, vy, vz);
        skirtNormals.push(nx, 0, nz);
        skirtIsTop.push(1.0);

        // Bottom datum vertex (aIsTop = 0.0, y = 0.0)
        skirtPositions.push(vx, 0, vz);
        skirtNormals.push(nx, 0, nz);
        skirtIsTop.push(0.0);
      }

      for (let i = 0; i < TERRAIN_SEGMENTS; i++) {
        const t0 = baseVertexOffset + i * 2;
        const b0 = t0 + 1;
        const t1 = t0 + 2;
        const b1 = t0 + 3;
        if (flipWinding) {
          skirtIndices.push(t0, t1, b0, t1, b1, b0);
        } else {
          skirtIndices.push(t0, b0, t1, t1, b0, b1);
        }
      }
    };

    // North edge (r = 0, c: 0..N, normal 0,0,-1)
    appendEdgeWall((i) => i, 0, -1, true);
    // South edge (r = N, c: 0..N, normal 0,0,1)
    appendEdgeWall((i) => TERRAIN_SEGMENTS * stride + i, 0, 1, false);
    // West edge (c = 0, r: 0..N, normal -1,0,0)
    appendEdgeWall((i) => i * stride, -1, 0, false);
    // East edge (c = N, r: 0..N, normal 1,0,0)
    appendEdgeWall((i) => i * stride + TERRAIN_SEGMENTS, 1, 0, true);

    const skirtGeo = this.trackGeometry(new THREE.BufferGeometry());
    skirtGeo.setAttribute(
      'position',
      new THREE.BufferAttribute(new Float32Array(skirtPositions), 3),
    );
    skirtGeo.setAttribute(
      'normal',
      new THREE.BufferAttribute(new Float32Array(skirtNormals), 3),
    );
    skirtGeo.setAttribute(
      'aIsTop',
      new THREE.BufferAttribute(new Float32Array(skirtIsTop), 1),
    );
    skirtGeo.setIndex(skirtIndices);
    skirtGeo.computeBoundingBox();
    skirtGeo.computeBoundingSphere();

    const skirtMat = this.trackMaterial(
      new THREE.ShaderMaterial({
        uniforms: {
          uTopColor: { value: palette.valley.clone() },
          uBottomColor: { value: palette.paper.clone().lerp(palette.valley, 0.45) },
          uStrataColor: { value: palette.contourMajor.color.clone() },
          uFogColor: { value: palette.paper.clone() },
          uFogNear: { value: fogNear },
          uFogFar: { value: fogFar },
          uExaggeration: { value: this.exaggeration },
          uDatumHeight: { value: this.currentDatumHeight },
          uLightDir: { value: this.currentLightDir.clone() },
        },
        vertexShader: SKIRT_VERTEX_SHADER,
        fragmentShader: SKIRT_FRAGMENT_SHADER,
      }),
    );

    const skirtMesh = new THREE.Mesh(skirtGeo, skirtMat);
    skirtMesh.name = 'terrain3d-skirt';
    skirtMesh.frustumCulled = false;
    this.sceneRoot.add(skirtMesh);
    this.skirtMaterial = skirtMat;
  }

  private buildDatumPlate(halfSpan: number, palette: ReliefThemePalette): void {
    if (!this.sceneRoot) return;

    const apronHalf = halfSpan * 1.14;
    const divisions = 12;
    const gridPoints: number[] = [];

    for (let i = 0; i <= divisions; i++) {
      const t = -apronHalf + (i / divisions) * (apronHalf * 2);
      gridPoints.push(-apronHalf, 0, t, apronHalf, 0, t);
      gridPoints.push(t, 0, -apronHalf, t, 0, apronHalf);
    }

    const gridGeo = this.trackGeometry(new THREE.BufferGeometry());
    gridGeo.setAttribute('position', new THREE.Float32BufferAttribute(gridPoints, 3));

    const gridMat = this.trackMaterial(
      new THREE.LineBasicMaterial({
        color: palette.crosshair.color,
        transparent: true,
        opacity: Math.max(0.22, palette.grid.alpha * 3.2),
        depthWrite: false,
      }),
    );

    const gridLines = new THREE.LineSegments(gridGeo, gridMat);
    gridLines.name = 'terrain3d-datum-grid';
    this.sceneRoot.add(gridLines);
    this.datumGridMaterial = gridMat;

    // Crisp geological block base perimeter frame at y = 0.002
    const framePts = [
      new THREE.Vector3(-halfSpan, 0.002, -halfSpan),
      new THREE.Vector3(halfSpan, 0.002, -halfSpan),
      new THREE.Vector3(halfSpan, 0.002, halfSpan),
      new THREE.Vector3(-halfSpan, 0.002, halfSpan),
      new THREE.Vector3(-halfSpan, 0.002, -halfSpan),
    ];
    const frameGeo = this.trackGeometry(new THREE.BufferGeometry().setFromPoints(framePts));
    const frameMat = this.trackMaterial(
      new THREE.LineBasicMaterial({
        color: palette.borderStrong,
        transparent: true,
        opacity: 0.72,
      }),
    );
    const frameLine = new THREE.Line(frameGeo, frameMat);
    frameLine.name = 'terrain3d-datum-frame';
    this.sceneRoot.add(frameLine);
    this.datumFrameMaterial = frameMat;
  }

  private buildOriginBeacon(
    field: ProceduralSurfaceField,
    spanKm: number,
    palette: ReliefThemePalette,
  ): void {
    if (!this.sceneRoot) return;

    const sample = field.sampleAt(0, 0);
    this.originBaseReliefY = sample.baseReliefY;
    const groundY = this.currentDatumHeight + this.originBaseReliefY * this.exaggeration;

    const unit = THREE.MathUtils.clamp(spanKm * 0.032, 0.14, 1.35);
    const group = new THREE.Group();
    group.name = 'terrain3d-search-origin';
    group.position.set(0, groundY, 0);

    const colMat = this.trackMaterial(
      new THREE.MeshStandardMaterial({
        color: palette.origin,
        emissive: palette.origin,
        emissiveIntensity: 0.25,
        roughness: 0.32,
        metalness: 0.18,
      }),
    );
    this.originColumnMaterial = colMat;

    const colHeight = unit * 2.6;
    const colGeo = this.trackGeometry(
      new THREE.CylinderGeometry(unit * 0.11, unit * 0.2, colHeight, 10),
    );
    const colMesh = new THREE.Mesh(colGeo, colMat);
    colMesh.position.y = colHeight * 0.5;
    group.add(colMesh);

    const capGeo = this.trackGeometry(new THREE.OctahedronGeometry(unit * 0.55, 0));
    const capMesh = new THREE.Mesh(capGeo, colMat);
    capMesh.position.y = colHeight + unit * 0.48;
    group.add(capMesh);

    const pulseGeo = this.trackGeometry(new THREE.RingGeometry(unit * 0.9, unit * 1.35, 32));
    pulseGeo.rotateX(-Math.PI / 2);
    const pulseMat = this.trackMaterial(
      new THREE.MeshBasicMaterial({
        color: palette.origin,
        transparent: true,
        opacity: 0.65,
        side: THREE.DoubleSide,
        depthWrite: false,
      }),
    );
    this.originPulseMaterial = pulseMat;

    const pulseMesh = new THREE.Mesh(pulseGeo, pulseMat);
    pulseMesh.position.y = unit * 0.08;
    group.add(pulseMesh);

    this.originPulseMesh = pulseMesh;
    this.originGroup = group;
    this.sceneRoot.add(group);
  }

  private buildSearchRadiusRing(
    field: ProceduralSurfaceField,
    radiusKm: number,
    spanKm: number,
    palette: ReliefThemePalette,
  ): void {
    if (!this.sceneRoot) return;

    const segments = 128;
    const basePoints: Array<{ x: number; z: number; baseReliefY: number }> = [];
    const positions: THREE.Vector3[] = [];
    const yLift = Math.max(0.03, spanKm * 0.004);

    for (let i = 0; i <= segments; i++) {
      const theta = (i / segments) * Math.PI * 2;
      const x = Math.cos(theta) * radiusKm;
      const z = Math.sin(theta) * radiusKm;
      const sample = field.sampleAt(x, z);
      basePoints.push({ x, z, baseReliefY: sample.baseReliefY });
      positions.push(
        new THREE.Vector3(
          x,
          this.currentDatumHeight + sample.baseReliefY * this.exaggeration + yLift,
          z,
        ),
      );
    }

    const geo = this.trackGeometry(new THREE.BufferGeometry().setFromPoints(positions));
    const mat = this.trackMaterial(
      new THREE.LineDashedMaterial({
        color: palette.radius,
        dashSize: spanKm * 0.045,
        gapSize: spanKm * 0.025,
        transparent: true,
        opacity: 0.9,
      }),
    );
    this.radiusLineMaterial = mat;

    const line = new THREE.Line(geo, mat);
    line.name = 'terrain3d-search-radius';
    line.computeLineDistances();
    this.sceneRoot.add(line);

    this.drapedLines.push({ line, basePoints, yLift, dashed: true });
  }

  private buildNorthCompassTick(
    field: ProceduralSurfaceField,
    radiusKm: number,
    spanKm: number,
    palette: ReliefThemePalette,
  ): void {
    if (!this.sceneRoot) return;

    const zNorth = -radiusKm * 1.08;
    const sample = field.sampleAt(0, zNorth);
    const baseY = this.currentDatumHeight + sample.baseReliefY * this.exaggeration;
    const unit = THREE.MathUtils.clamp(spanKm * 0.042, 0.18, 1.8);
    const yLift = unit * 0.16;

    // North chevron pointing strictly along -Z (geographic North)
    const shape = new THREE.Shape();
    shape.moveTo(0, unit * 1.4);
    shape.lineTo(-unit * 0.72, -unit * 0.55);
    shape.lineTo(0, -unit * 0.15);
    shape.lineTo(unit * 0.72, -unit * 0.55);
    shape.closePath();

    const chevronGeo = this.trackGeometry(
      new THREE.ExtrudeGeometry(shape, {
        depth: unit * 0.16,
        bevelEnabled: false,
      }),
    );
    chevronGeo.rotateX(-Math.PI / 2);

    const chevronMat = this.trackMaterial(
      new THREE.MeshStandardMaterial({
        color: palette.coverage,
        emissive: palette.coverage,
        emissiveIntensity: 0.22,
        roughness: 0.35,
        metalness: 0.15,
      }),
    );
    this.compassAccentMaterial = chevronMat;

    const chevronMesh = new THREE.Mesh(chevronGeo, chevronMat);
    chevronMesh.name = 'terrain3d-north-chevron';
    chevronMesh.position.set(0, baseY + yLift, zNorth);
    this.sceneRoot.add(chevronMesh);

    // Subtle '+' cardinal registration tick anchored right below North chevron
    const tickArm = unit * 0.52;
    const tickPts = [
      new THREE.Vector3(-tickArm, baseY + yLift * 0.45, zNorth + unit * 0.9),
      new THREE.Vector3(tickArm, baseY + yLift * 0.45, zNorth + unit * 0.9),
      new THREE.Vector3(0, baseY + yLift * 0.45, zNorth + unit * 0.9 - tickArm),
      new THREE.Vector3(0, baseY + yLift * 0.45, zNorth + unit * 0.9 + tickArm),
    ];
    const tickGeo = this.trackGeometry(new THREE.BufferGeometry().setFromPoints(tickPts));
    const tickMat = this.trackMaterial(
      new THREE.LineBasicMaterial({
        color: palette.crosshair.color,
        transparent: true,
        opacity: 0.85,
      }),
    );
    this.compassTickMaterial = tickMat;

    const tickLines = new THREE.LineSegments(tickGeo, tickMat);
    tickLines.name = 'terrain3d-north-tick';
    this.sceneRoot.add(tickLines);
  }

  private buildCoveragePerimeter(
    bbox: BoundingBox,
    centerLat: number,
    centerLon: number,
    halfSpan: number,
    spanKm: number,
    field: ProceduralSurfaceField,
    palette: ReliefThemePalette,
  ): void {
    if (!this.sceneRoot) return;

    const nw = projectToEnuKm(bbox.max_lat, bbox.min_lon, centerLat, centerLon);
    const se = projectToEnuKm(bbox.min_lat, bbox.max_lon, centerLat, centerLon);

    const minX = Math.min(nw.dxKm, se.dxKm);
    const maxX = Math.max(nw.dxKm, se.dxKm);
    const minZ = Math.min(nw.dzKm, se.dzKm);
    const maxZ = Math.max(nw.dzKm, se.dzKm);

    const overlaps =
      maxX >= -halfSpan && minX <= halfSpan && maxZ >= -halfSpan && minZ <= halfSpan;
    if (!overlaps) return;

    const yLift = Math.max(0.035, spanKm * 0.005);
    const mat = this.trackMaterial(
      new THREE.LineDashedMaterial({
        color: palette.coverage,
        dashSize: spanKm * 0.06,
        gapSize: spanKm * 0.03,
        transparent: true,
        opacity: 0.86,
      }),
    );
    this.coverageLineMaterial = mat;

    const coverageGroup = new THREE.Group();
    coverageGroup.name = 'terrain3d-coverage-group';
    coverageGroup.visible = this.showCoverage;
    this.sceneRoot.add(coverageGroup);
    this.coverageGroup = coverageGroup;

    const addDrapedEdge = (
      x0: number,
      z0: number,
      x1: number,
      z1: number,
      steps = 48,
    ): void => {
      const basePoints: Array<{ x: number; z: number; baseReliefY: number }> = [];
      const positions: THREE.Vector3[] = [];
      for (let i = 0; i <= steps; i++) {
        const t = i / steps;
        const x = THREE.MathUtils.lerp(x0, x1, t);
        const z = THREE.MathUtils.lerp(z0, z1, t);
        const sample = field.sampleAt(x, z);
        basePoints.push({ x, z, baseReliefY: sample.baseReliefY });
        positions.push(
          new THREE.Vector3(
            x,
            this.currentDatumHeight + sample.baseReliefY * this.exaggeration + yLift,
            z,
          ),
        );
      }
      const geo = this.trackGeometry(new THREE.BufferGeometry().setFromPoints(positions));
      const line = new THREE.Line(geo, mat);
      line.name = 'terrain3d-coverage-edge';
      line.computeLineDistances();
      coverageGroup.add(line);
      this.drapedLines.push({ line, basePoints, yLift, dashed: true });
    };

    let drewBoundaryEdge = false;
    const clampedMinX = Math.max(-halfSpan, minX);
    const clampedMaxX = Math.min(halfSpan, maxX);
    const clampedMinZ = Math.max(-halfSpan, minZ);
    const clampedMaxZ = Math.min(halfSpan, maxZ);

    if (minZ >= -halfSpan && minZ <= halfSpan && clampedMaxX > clampedMinX) {
      addDrapedEdge(clampedMinX, minZ, clampedMaxX, minZ);
      drewBoundaryEdge = true;
    }
    if (maxZ >= -halfSpan && maxZ <= halfSpan && clampedMaxX > clampedMinX) {
      addDrapedEdge(clampedMinX, maxZ, clampedMaxX, maxZ);
      drewBoundaryEdge = true;
    }
    if (minX >= -halfSpan && minX <= halfSpan && clampedMaxZ > clampedMinZ) {
      addDrapedEdge(minX, clampedMinZ, minX, clampedMaxZ);
      drewBoundaryEdge = true;
    }
    if (maxX >= -halfSpan && maxX <= halfSpan && clampedMaxZ > clampedMinZ) {
      addDrapedEdge(maxX, clampedMinZ, maxX, clampedMaxZ);
      drewBoundaryEdge = true;
    }

    // When the entire slab lies inside the regional extract envelope, mark the datum base
    // with crisp coverage corner brackets rather than misrepresenting the slab border as the bbox edge
    if (!drewBoundaryEdge) {
      const arm = spanKm * 0.14;
      const frame = halfSpan * 1.03;
      const y = 0.008;
      const segmentsPts = [
        new THREE.Vector3(-frame, y, -frame + arm),
        new THREE.Vector3(-frame, y, -frame),
        new THREE.Vector3(-frame, y, -frame),
        new THREE.Vector3(-frame + arm, y, -frame),

        new THREE.Vector3(frame - arm, y, -frame),
        new THREE.Vector3(frame, y, -frame),
        new THREE.Vector3(frame, y, -frame),
        new THREE.Vector3(frame, y, -frame + arm),

        new THREE.Vector3(frame, y, frame - arm),
        new THREE.Vector3(frame, y, frame),
        new THREE.Vector3(frame, y, frame),
        new THREE.Vector3(frame - arm, y, frame),

        new THREE.Vector3(-frame + arm, y, frame),
        new THREE.Vector3(-frame, y, frame),
        new THREE.Vector3(-frame, y, frame),
        new THREE.Vector3(-frame, y, frame - arm),
      ];
      const bracketGeo = this.trackGeometry(new THREE.BufferGeometry().setFromPoints(segmentsPts));

      const bracketMat = this.trackMaterial(
        new THREE.LineBasicMaterial({
          color: palette.coverage,
          transparent: true,
          opacity: 0.78,
        }),
      );
      this.coverageBracketMaterial = bracketMat;

      const brackets = new THREE.LineSegments(bracketGeo, bracketMat);
      brackets.name = 'terrain3d-coverage-enclosure';
      coverageGroup.add(brackets);
    }
  }

  private buildPlaceBeacons(
    params: Terrain3DSceneParams,
    spanKm: number,
    halfSpan: number,
    field: ProceduralSurfaceField,
    elevationsByPlaceId: Map<string, PlaceElevationInfo | null>,
    palette: ReliefThemePalette,
  ): void {
    if (!this.sceneRoot) return;

    const verifiedEles: number[] = [];
    for (const info of elevationsByPlaceId.values()) {
      if (info) verifiedEles.push(info.eleM);
    }

    const hasVerifiedEles = verifiedEles.length > 0;
    const minEle = hasVerifiedEles ? Math.min(...verifiedEles) : 0;
    const maxEle = hasVerifiedEles ? Math.max(...verifiedEles) : 0;
    const minRefEle = hasVerifiedEles ? Math.max(0, Math.floor((minEle - 120) / 50) * 50) : 0;
    const eleScale = hasVerifiedEles ? Math.max(maxEle - minRefEle, 240) : 1;

    const beaconUnit = THREE.MathUtils.clamp(spanKm * 0.032, 0.14, 1.45);
    const minStem = spanKm * 0.038;
    const stemRange = spanKm * 0.17;
    const maxStem = spanKm * 0.25;

    // Shared beacon geometries disposed together on rebuild/dispose
    const peakCrystalGeo = this.trackGeometry(new THREE.OctahedronGeometry(beaconUnit * 0.92, 0));
    const unitStemGeo = this.trackGeometry(
      new THREE.CylinderGeometry(beaconUnit * 0.13, beaconUnit * 0.22, 1, 8),
    );
    const hydroDropletGeo = this.trackGeometry(new THREE.OctahedronGeometry(beaconUnit * 0.72, 0));
    hydroDropletGeo.scale(0.84, 1.35, 0.84);
    const hydroRingGeo = this.trackGeometry(
      new THREE.TorusGeometry(beaconUnit * 0.86, beaconUnit * 0.16, 6, 14),
    );
    hydroRingGeo.rotateX(-Math.PI / 2);
    const forestPrismGeo = this.trackGeometry(
      new THREE.CylinderGeometry(beaconUnit * 0.62, beaconUnit * 0.86, beaconUnit * 1.45, 6),
    );
    const beachPrismGeo = this.trackGeometry(
      new THREE.CylinderGeometry(beaconUnit * 0.42, beaconUnit * 0.92, beaconUnit * 1.05, 4),
    );
    const haloRingGeo = this.trackGeometry(
      new THREE.RingGeometry(beaconUnit * 1.15, beaconUnit * 1.65, 24),
    );
    haloRingGeo.rotateX(-Math.PI / 2);

    for (const place of params.places) {
      if (!Number.isFinite(place.latitude) || !Number.isFinite(place.longitude)) continue;

      const { dxKm, dzKm } = projectToEnuKm(
        place.latitude,
        place.longitude,
        params.centerLat,
        params.centerLon,
      );

      // Clamp height query gracefully within slab neighborhood if an outlier centroid lies past edge
      const sampleX = THREE.MathUtils.clamp(dxKm, -halfSpan, halfSpan);
      const sampleZ = THREE.MathUtils.clamp(dzKm, -halfSpan, halfSpan);
      const sample = field.sampleAt(sampleX, sampleZ);
      const baseReliefY = sample.baseReliefY;
      const groundY = this.currentDatumHeight + baseReliefY * this.exaggeration;

      const verifiedEle = elevationsByPlaceId.get(place.id) ?? null;
      const isPeak = place.terrain_category === 'hills_peaks';
      const isHydro =
        HYDRO_CATEGORIES.has(place.terrain_category) || Boolean(place.carto_style?.is_hydro);

      let categoryToken = place.terrain_category;
      if (isPeak) categoryToken = 'hills_peaks';
      else if (!palette.terrainColors[categoryToken]) {
        categoryToken = isHydro ? 'rivers' : 'forests';
      }
      const baseColor = (
        palette.terrainColors[categoryToken] ??
        palette.terrainColors.forests
      ).clone();

      const group = new THREE.Group();
      group.name = `terrain3d-beacon-${place.id}`;
      group.position.set(dxKm, groundY, dzKm);

      let baseStemHeight = 0;
      if (verifiedEle) {
        const normEle = THREE.MathUtils.clamp((verifiedEle.eleM - minRefEle) / eleScale, 0.05, 1.0);
        baseStemHeight = THREE.MathUtils.clamp(minStem + normEle * stemRange, minStem, maxStem);
      } else if (isPeak) {
        baseStemHeight = minStem * 0.72;
      }

      const exagStemScale = 0.7 + 0.3 * this.exaggeration;
      const actualStemHeight = baseStemHeight * exagStemScale;

      let material: THREE.MeshStandardMaterial;
      if (isHydro) {
        material = this.trackMaterial(
          new THREE.MeshPhysicalMaterial({
            color: baseColor,
            emissive: baseColor,
            emissiveIntensity: 0.08,
            roughness: 0.16,
            metalness: 0.1,
            clearcoat: 0.75,
            clearcoatRoughness: 0.12,
            flatShading: true,
          }),
        );
      } else {
        material = this.trackMaterial(
          new THREE.MeshStandardMaterial({
            color: baseColor,
            emissive: baseColor,
            emissiveIntensity: 0.08,
            roughness: 0.34,
            metalness: 0.18,
            flatShading: true,
          }),
        );
      }

      let stemMesh: THREE.Mesh | null = null;
      if (baseStemHeight > 0) {
        stemMesh = new THREE.Mesh(unitStemGeo, material);
        stemMesh.scale.set(1, actualStemHeight, 1);
        stemMesh.position.y = actualStemHeight * 0.5;
        group.add(stemMesh);
      }

      let headMesh: THREE.Mesh;
      let headRadius = beaconUnit;
      let headOffsetAboveStem = beaconUnit * 0.78;
      if (isPeak || (verifiedEle && !isHydro && place.terrain_category !== 'forests' && place.terrain_category !== 'beaches')) {
        headMesh = new THREE.Mesh(peakCrystalGeo, material);
        headOffsetAboveStem = beaconUnit * 0.78;
        headMesh.position.y = actualStemHeight + headOffsetAboveStem;
        headRadius = beaconUnit * 0.92;
      } else if (isHydro) {
        headMesh = new THREE.Mesh(hydroDropletGeo, material);
        headOffsetAboveStem = actualStemHeight > 0 ? beaconUnit * 0.9 : beaconUnit * 1.15;
        headMesh.position.y = actualStemHeight + headOffsetAboveStem;
        const ringMesh = new THREE.Mesh(hydroRingGeo, material);
        ringMesh.position.y = 0;
        headMesh.add(ringMesh);
        headRadius = beaconUnit * 0.95;
      } else if (place.terrain_category === 'beaches') {
        headMesh = new THREE.Mesh(beachPrismGeo, material);
        headOffsetAboveStem = actualStemHeight > 0 ? beaconUnit * 0.55 : beaconUnit * 0.62;
        headMesh.position.y = actualStemHeight + headOffsetAboveStem;
        headRadius = beaconUnit * 0.88;
      } else {
        headMesh = new THREE.Mesh(forestPrismGeo, material);
        headOffsetAboveStem = actualStemHeight > 0 ? beaconUnit * 0.75 : beaconUnit * 0.8;
        headMesh.position.y = actualStemHeight + headOffsetAboveStem;
        headRadius = beaconUnit * 0.88;
      }

      headMesh.layers.enable(1);
      headMesh.userData.placeId = place.id;
      group.add(headMesh);

      const haloMaterial = this.trackMaterial(
        new THREE.MeshBasicMaterial({
          color: baseColor,
          transparent: true,
          opacity: 0.0,
          side: THREE.DoubleSide,
          depthWrite: false,
        }),
      );
      const haloMesh = new THREE.Mesh(haloRingGeo, haloMaterial);
      haloMesh.position.y = beaconUnit * 0.05;
      haloMesh.visible = false;
      group.add(haloMesh);

      this.sceneRoot.add(group);
      this.pickTargets.push(headMesh);

      const topWorldPos = new THREE.Vector3(
        dxKm,
        groundY + headMesh.position.y + headRadius,
        dzKm,
      );

      const entry: BeaconEntry = {
        place,
        dxKm,
        dzKm,
        baseReliefY,
        verifiedEle,
        isPeak,
        isHydro,
        baseStemHeight,
        headOffsetAboveStem,
        headRadius,
        group,
        pickMesh: headMesh,
        headMesh,
        stemMesh,
        haloMesh,
        material,
        haloMaterial,
        categoryToken,
        baseColor,
        topWorldPos,
      };
      this.beacons.push(entry);
      this.beaconById.set(place.id, entry);
    }

    this.updateBeaconVisualStates();
  }

  private updateOverlayHeightsForExaggeration(): void {
    if (this.originGroup) {
      const originY = this.currentDatumHeight + this.originBaseReliefY * this.exaggeration;
      this.originGroup.position.y = originY;
    }

    for (let i = 0; i < this.drapedLines.length; i++) {
      const item = this.drapedLines[i];
      const posAttr = item.line.geometry.attributes.position as THREE.BufferAttribute;
      for (let p = 0; p < item.basePoints.length; p++) {
        const bp = item.basePoints[p];
        posAttr.setY(
          p,
          this.currentDatumHeight + bp.baseReliefY * this.exaggeration + item.yLift,
        );
      }
      posAttr.needsUpdate = true;
      if (item.dashed) {
        item.line.computeLineDistances();
      }
    }
  }

  private updateBeaconHeightsForExaggeration(): void {
    const exagStemScale = 0.7 + 0.3 * this.exaggeration;

    for (let i = 0; i < this.beacons.length; i++) {
      const entry = this.beacons[i];
      const groundY = this.currentDatumHeight + entry.baseReliefY * this.exaggeration;
      entry.group.position.y = groundY;

      if (entry.baseStemHeight > 0 && entry.stemMesh) {
        const stemHeight = entry.baseStemHeight * exagStemScale;
        entry.stemMesh.scale.set(1, stemHeight, 1);
        entry.stemMesh.position.y = stemHeight * 0.5;
        entry.headMesh.position.y = stemHeight + entry.headOffsetAboveStem;
      }

      entry.topWorldPos.set(
        entry.dxKm,
        groundY + entry.headMesh.position.y + entry.headRadius,
        entry.dzKm,
      );
    }
  }

  private updateBeaconVisualStates(): void {
    for (let i = 0; i < this.beacons.length; i++) {
      const entry = this.beacons[i];
      const isSelected = entry.place.id === this.selectedPlaceId;
      const isHovered = entry.place.id === this.hoveredPlaceId;

      if (isSelected) {
        entry.headMesh.scale.setScalar(1.32);
        entry.material.emissiveIntensity = 0.72;
        if (entry.haloMesh && entry.haloMaterial) {
          entry.haloMesh.visible = true;
          entry.haloMaterial.opacity = 0.85;
        }
      } else if (isHovered) {
        entry.headMesh.scale.setScalar(1.18);
        entry.material.emissiveIntensity = 0.46;
        if (entry.haloMesh && entry.haloMaterial) {
          entry.haloMesh.visible = true;
          entry.haloMaterial.opacity = 0.52;
        }
      } else {
        entry.headMesh.scale.setScalar(1.0);
        entry.headMesh.rotation.y = 0;
        entry.material.emissiveIntensity = 0.08;
        if (entry.haloMesh && entry.haloMaterial) {
          entry.haloMesh.visible = false;
          entry.haloMaterial.opacity = 0.0;
        }
      }
    }
  }

  private applyThemeToScene(palette: ReliefThemePalette): void {
    if (!this.scene) return;

    this.scene.background = palette.paper.clone();
    const fogNear = this.currentSpanKm * 3.1;
    const fogFar = this.currentSpanKm * 6.8;
    this.scene.fog = new THREE.Fog(palette.paper.clone(), fogNear, fogFar);

    if (this.hemiLight) {
      this.hemiLight.color.setHex(palette.isNight ? 0x7cb9a4 : 0xf6f8f4);
      this.hemiLight.groundColor.setHex(palette.isNight ? 0x13201a : 0x8f9d90);
      this.hemiLight.intensity = palette.isNight ? 0.95 : 1.15;
    }
    if (this.keyLight) {
      this.keyLight.color.setHex(palette.isNight ? 0xd9ecdf : 0xfff9ef);
      this.keyLight.intensity = palette.isNight ? 1.55 : 1.75;
    }
    if (this.fillLight) {
      this.fillLight.color.setHex(palette.isNight ? 0x5c94b8 : 0xcbe2ef);
      this.fillLight.intensity = palette.isNight ? 0.65 : 0.55;
    }

    if (this.terrainMaterial) {
      const u = this.terrainMaterial.uniforms;
      u.uValleyColor.value.copy(palette.valley);
      u.uFoothillColor.value.copy(palette.foothill);
      u.uUplandColor.value.copy(palette.upland);
      u.uRidgeColor.value.copy(palette.ridge);
      u.uContourColor.value.copy(palette.contourMinor.color);
      u.uIndexContourColor.value.copy(palette.contourMajor.color);
      u.uContourAlpha.value = palette.contourMinor.alpha;
      u.uIndexContourAlpha.value = palette.contourMajor.alpha;
      u.uWaterTint.value.copy(palette.hydro.color);
      u.uWaterAlpha.value = palette.hydro.alpha;
      u.uFogColor.value.copy(palette.paper);
      u.uFogNear.value = fogNear;
      u.uFogFar.value = fogFar;
      u.uIsNight.value = palette.isNight ? 1.0 : 0.0;
    }

    if (this.skirtMaterial) {
      const su = this.skirtMaterial.uniforms;
      su.uTopColor.value.copy(palette.valley);
      su.uBottomColor.value.copy(palette.paper).lerp(palette.valley, 0.45);
      su.uStrataColor.value.copy(palette.contourMajor.color);
      su.uFogColor.value.copy(palette.paper);
      su.uFogNear.value = fogNear;
      su.uFogFar.value = fogFar;
    }

    if (this.datumGridMaterial) {
      this.datumGridMaterial.color.copy(palette.crosshair.color);
      this.datumGridMaterial.opacity = Math.max(0.22, palette.grid.alpha * 3.2);
    }
    if (this.datumFrameMaterial) {
      this.datumFrameMaterial.color.copy(palette.borderStrong);
    }
    if (this.radiusLineMaterial) {
      this.radiusLineMaterial.color.copy(palette.radius);
    }
    if (this.coverageLineMaterial) {
      this.coverageLineMaterial.color.copy(palette.coverage);
    }
    if (this.coverageBracketMaterial) {
      this.coverageBracketMaterial.color.copy(palette.coverage);
    }
    if (this.originColumnMaterial) {
      this.originColumnMaterial.color.copy(palette.origin);
      this.originColumnMaterial.emissive.copy(palette.origin);
    }
    if (this.originPulseMaterial) {
      this.originPulseMaterial.color.copy(palette.origin);
    }
    if (this.compassAccentMaterial) {
      this.compassAccentMaterial.color.copy(palette.coverage);
      this.compassAccentMaterial.emissive.copy(palette.coverage);
    }
    if (this.compassTickMaterial) {
      this.compassTickMaterial.color.copy(palette.crosshair.color);
    }

    for (let i = 0; i < this.beacons.length; i++) {
      const entry = this.beacons[i];
      const nextColor =
        palette.terrainColors[entry.categoryToken] ?? palette.terrainColors.forests;
      entry.baseColor.copy(nextColor);
      entry.material.color.copy(nextColor);
      entry.material.emissive.copy(nextColor);
      if (entry.haloMaterial) {
        entry.haloMaterial.color.copy(nextColor);
      }
    }
  }

  private applyCameraPreset(preset: CameraPreset, animate: boolean): void {
    const spanKm = this.currentSpanKm;
    const baseTargetY =
      this.currentDatumHeight + this.currentSpanKm * 0.08 * Math.min(this.exaggeration, 2.2);

    const toPos = new THREE.Vector3();
    const toTarget = new THREE.Vector3(0, baseTargetY, 0);

    switch (preset) {
      case 'oblique':
        toPos.set(-spanKm * 0.92, spanKm * 0.56, spanKm * 1.36);
        toTarget.set(0, baseTargetY + spanKm * 0.04, -spanKm * 0.08);
        break;
      case 'zenith':
        // Small +Z offset maintains polar angle > minPolarAngle (0.14 rad) for clean OrbitControls
        toPos.set(0, spanKm * 2.15, spanKm * 0.35);
        break;
      case 'reset':
      case 'overview':
      default:
        toPos.set(spanKm * 0.85, spanKm * 0.94, spanKm * 1.44);
        break;
    }

    this.startOrSnapCameraTransition(toPos, toTarget, animate);
  }

  private startOrSnapCameraTransition(
    toPos: THREE.Vector3,
    toTarget: THREE.Vector3,
    animate: boolean,
  ): void {
    if (!this.camera || !this.controls) return;

    if (!animate || this.reducedMotion) {
      this.cameraTransition = null;
      this.camera.position.copy(toPos);
      this.controls.target.copy(toTarget);
      this.controls.update();
      this.updateCalloutScreenPosition();
      return;
    }

    this.cameraTransition = {
      startTimeMs: typeof performance !== 'undefined' ? performance.now() : Date.now(),
      durationMs: CAMERA_TRANSITION_MS,
      fromPos: this.camera.position.clone(),
      toPos: toPos.clone(),
      fromTarget: this.controls.target.clone(),
      toTarget: toTarget.clone(),
    };
  }

  private snapCameraTransition(): void {
    if (!this.cameraTransition || !this.camera || !this.controls) return;
    this.camera.position.copy(this.cameraTransition.toPos);
    this.controls.target.copy(this.cameraTransition.toTarget);
    this.cameraTransition = null;
    this.controls.update();
    this.updateCalloutScreenPosition();
    this.renderOnce();
  }

  private updateCalloutContent(): void {
    if (!this.calloutEl) return;

    const targetId = this.hoveredPlaceId ?? this.selectedPlaceId;
    const entry = targetId ? this.beaconById.get(targetId) : undefined;
    if (!entry) {
      this.calloutEl.hidden = true;
      this.lastCalloutX = Number.NaN;
      this.lastCalloutY = Number.NaN;
      return;
    }

    const { place, verifiedEle } = entry;
    const title = escapeHtml(place.display_name || place.name || place.id);
    const category = escapeHtml(formatCategoryLabel(place.terrain_category));
    const distance = escapeHtml(place.distance_display || 'Distance unmeasured');

    const eleSourceLabels: Record<string, string> = {
      tag_verified_metres: 'OSM verified m',
      tag_converted_feet: 'OSM converted m',
    };
    const eleSourceLabel = verifiedEle
      ? escapeHtml(
          eleSourceLabels[verifiedEle.source] ??
            String(verifiedEle.source).replace(/_/g, ' '),
        )
      : '';
    const eleHtml = verifiedEle
      ? `<div class="terrain3d-callout-ele mono-value" style="margin-top:3px;font-family:var(--font-mono,'JetBrains Mono',monospace);font-size:11px;color:var(--accent-topo,#9a481b);">
          ${Math.round(verifiedEle.eleM).toLocaleString()} m (${eleSourceLabel})
        </div>`
      : '';

    this.calloutEl.innerHTML = `
      <div style="font-weight:600;color:var(--ink-primary,#141f19);margin-bottom:2px;">${title}</div>
      <div style="font-size:11px;color:var(--ink-secondary,#3a4b42);">${category}</div>
      <div style="font-size:11px;color:var(--ink-muted,#57685e);margin-top:2px;">${distance}</div>
      ${eleHtml}
    `;

    this.lastCalloutX = Number.NaN;
    this.lastCalloutY = Number.NaN;
    this.updateCalloutScreenPosition();
  }

  private updateCalloutScreenPosition(): void {
    if (!this.calloutEl || !this.camera || !this.isActive) return;

    const targetId = this.hoveredPlaceId ?? this.selectedPlaceId;
    const entry = targetId ? this.beaconById.get(targetId) : undefined;
    if (!entry) {
      this.calloutEl.hidden = true;
      return;
    }

    this.camera.updateMatrixWorld();
    this.projVec.copy(entry.topWorldPos).project(this.camera);

    if (
      this.projVec.z < -1 ||
      this.projVec.z > 1 ||
      this.projVec.x < -1.08 ||
      this.projVec.x > 1.08 ||
      this.projVec.y < -1.08 ||
      this.projVec.y > 1.08
    ) {
      this.calloutEl.hidden = true;
      return;
    }

    const { width, height } = this.measureHostSize();
    const rawX = ((this.projVec.x + 1) * 0.5) * width;
    const rawY = ((-this.projVec.y + 1) * 0.5) * height;
    const clampedX = THREE.MathUtils.clamp(rawX, 84, Math.max(84, width - 84));
    const clampedY = THREE.MathUtils.clamp(rawY, 54, Math.max(54, height - 24));

    this.calloutEl.hidden = false;
    if (
      Number.isNaN(this.lastCalloutX) ||
      Math.abs(clampedX - this.lastCalloutX) > 0.25 ||
      Math.abs(clampedY - this.lastCalloutY) > 0.25
    ) {
      this.lastCalloutX = clampedX;
      this.lastCalloutY = clampedY;
      this.calloutEl.style.left = `${clampedX.toFixed(1)}px`;
      this.calloutEl.style.top = `${clampedY.toFixed(1)}px`;
    }
  }

  private setPointerFromEvent(event: PointerEvent): void {
    if (!this.renderer) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    this.pointerNdc.set(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1,
    );
  }

  private pickPlaceId(event: PointerEvent): string | null {
    if (!this.camera || this.pickTargets.length === 0) return null;
    this.setPointerFromEvent(event);
    this.raycaster.setFromCamera(this.pointerNdc, this.camera);
    const hits = this.raycaster.intersectObjects(this.pickTargets, false);
    if (hits.length === 0) return null;
    const hitId = hits[0].object.userData.placeId;
    return typeof hitId === 'string' ? hitId : null;
  }

  private handleKeyDown(event: KeyboardEvent): void {
    if (!this.isActive || !this.webglSupported) return;
    const stepKm = Math.max(0.6, this.currentSpanKm * 0.14);
    let handled = true;

    if (event.shiftKey) {
      if (event.key === 'ArrowLeft') this.panStep(-stepKm, 0);
      else if (event.key === 'ArrowRight') this.panStep(stepKm, 0);
      else if (event.key === 'ArrowUp') this.panStep(0, stepKm);
      else if (event.key === 'ArrowDown') this.panStep(0, -stepKm);
      else handled = false;
    } else if (event.key === 'ArrowLeft') {
      this.orbitStep(Math.PI / 12, 0);
    } else if (event.key === 'ArrowRight') {
      this.orbitStep(-Math.PI / 12, 0);
    } else if (event.key === 'ArrowUp') {
      this.orbitStep(0, -Math.PI / 18);
    } else if (event.key === 'ArrowDown') {
      this.orbitStep(0, Math.PI / 18);
    } else if (event.key === '+' || event.key === '=') {
      this.zoomStep(0.8);
    } else if (event.key === '-' || event.key === '_') {
      this.zoomStep(1.25);
    } else if (event.key === '0') {
      this.setCameraPreset('overview');
      this.onPresetChange?.('overview');
    } else if (event.key === '1') {
      this.setCameraPreset('oblique');
      this.onPresetChange?.('oblique');
    } else if (event.key === '2') {
      this.setCameraPreset('zenith');
      this.onPresetChange?.('zenith');
    } else {
      handled = false;
    }

    if (handled) {
      event.preventDefault();
    }
  }

  private handlePointerMove(event: PointerEvent): void {
    if (!this.renderer || !this.isActive) return;

    if (event.buttons !== 0) {
      if (this.hoveredPlaceId !== null) {
        this.hoveredPlaceId = null;
        this.updateBeaconVisualStates();
        this.updateCalloutContent();
        this.requestSingleRender();
      }
      return;
    }

    const hitId = this.pickPlaceId(event);
    this.renderer.domElement.style.cursor = hitId ? 'pointer' : 'grab';

    if (hitId !== this.hoveredPlaceId) {
      this.hoveredPlaceId = hitId;
      this.updateBeaconVisualStates();
      this.updateCalloutContent();
      this.requestSingleRender();
    }
  }

  private handlePointerUp(event: PointerEvent): void {
    const down = this.pointerDownPos;
    this.pointerDownPos = null;
    if (!down || !this.isActive) return;

    const dragDist = Math.hypot(event.clientX - down.x, event.clientY - down.y);
    if (dragDist >= DRAG_CLICK_THRESHOLD_PX) return;

    const hitId = this.pickPlaceId(event);
    if (hitId) {
      this.selectPlace(hitId, false);
      this.onPlaceSelect(hitId);
    }
  }

  private handleResize(): void {
    if (!this.renderer || !this.camera || this.disposed) return;

    const { width, height } = this.measureHostSize();
    const dpr =
      typeof window !== 'undefined' ? Math.min(window.devicePixelRatio || 1, 2) : 1;

    this.renderer.setPixelRatio(dpr);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();

    this.updateCalloutScreenPosition();
    this.renderOnce();
  }

  private handleVisibilityChange(): void {
    if (typeof document === 'undefined') return;
    if (document.hidden) {
      this.pauseLoop();
    } else if (this.isActive) {
      this.timer?.reset();
      this.syncAnimationLoop();
      this.renderOnce();
    }
  }

  private pauseLoop(): void {
    this.renderer?.setAnimationLoop(null);
  }

  private syncAnimationLoop(): void {
    if (!this.renderer || !this.webglSupported) return;
    const isHidden = typeof document !== 'undefined' && document.hidden;

    if (!this.isActive || isHidden || this.reducedMotion) {
      this.renderer.setAnimationLoop(null);
      return;
    }

    this.timer?.reset();
    this.renderer.setAnimationLoop(this.boundAnimateFrame);
  }

  private requestSingleRender(): void {
    if (this.reducedMotion || !this.isActive) {
      this.renderOnce();
    }
  }

  private renderOnce(): void {
    if (!this.renderer || !this.scene || !this.camera || !this.isActive || !this.webglSupported) {
      return;
    }
    this.controls?.update(0);
    this.updateCalloutScreenPosition();
    this.renderer.render(this.scene, this.camera);
  }

  private tickFrame(timestamp: number): void {
    if (!this.renderer || !this.scene || !this.camera || !this.isActive) return;

    let delta = 0.016;
    let elapsed = 0;
    if (this.timer) {
      this.timer.update(timestamp);
      delta = Math.min(this.timer.getDelta(), 0.1);
      elapsed = this.timer.getElapsed();
    }

    if (this.cameraTransition && this.controls) {
      const nowMs = typeof performance !== 'undefined' ? performance.now() : Date.now();
      const rawT = (nowMs - this.cameraTransition.startTimeMs) / this.cameraTransition.durationMs;
      const eased = easeOutCubic(rawT);

      this.camera.position.lerpVectors(
        this.cameraTransition.fromPos,
        this.cameraTransition.toPos,
        eased,
      );
      this.controls.target.lerpVectors(
        this.cameraTransition.fromTarget,
        this.cameraTransition.toTarget,
        eased,
      );

      if (rawT >= 1) {
        this.camera.position.copy(this.cameraTransition.toPos);
        this.controls.target.copy(this.cameraTransition.toTarget);
        this.cameraTransition = null;
      }
    }

    this.controls?.update(delta);

    // Subtle cartographic origin pulse & active beacon crystal shimmer
    if (this.originPulseMesh && this.originPulseMaterial && !this.reducedMotion) {
      const cycle = (elapsed * 0.65) % 1;
      const pulseScale = 0.85 + cycle * 1.45;
      this.originPulseMesh.scale.set(pulseScale, 1, pulseScale);
      this.originPulseMaterial.opacity = (1 - cycle) * 0.68;
    }

    const activeId = this.hoveredPlaceId ?? this.selectedPlaceId;
    if (activeId && !this.reducedMotion) {
      const activeBeacon = this.beaconById.get(activeId);
      if (activeBeacon) {
        activeBeacon.headMesh.rotation.y = elapsed * 0.9;
      }
    }

    this.updateCalloutScreenPosition();
    this.renderer.render(this.scene, this.camera);
  }
}
