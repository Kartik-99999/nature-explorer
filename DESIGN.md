---
# gstack: design-md-format=spec
colors:
  bg_canvas: "#EAECE6"
  bg_surface: "#FAFBF8"
  bg_surface_alt: "#E4E8DF"
  border_subtle: "#CBD3C7"
  border_strong: "#8C9C8D"
  border_control: "#6D7D70"
  ink_primary: "#141F19"
  ink_secondary: "#3A4B42"
  ink_muted: "#57685E"
  accent_primary: "#145343"
  accent_primary_hover: "#0C3B2F"
  accent_hydro: "#0B5B85"
  accent_topo: "#9A481B"
  status_public: "#186C3B"
  status_permissive: "#965810"
  status_restricted: "#A82E24"
  status_unknown: "#4B5953"
  night_canvas: "#0C1310"
  night_surface: "#121C17"
  night_surface_alt: "#1A2721"
  night_ink: "#E5EDE7"
  night_ink_muted: "#95A89D"
  night_accent: "#54BD9C"
  relief_paper: "#EAECE4"
  relief_valley: "#DCE4D5"
  relief_foothill: "#CBD8C4"
  relief_upland: "#D8D3C2"
  relief_ridge: "#EAE3D3"
  glass_surface: "rgba(250, 251, 248, 0.90)"
typography:
  display: "Newsreader"
  body: "Source Sans 3"
  data_mono: "JetBrains Mono"
spacing:
  base_unit_px: 4
  scale: [4, 8, 12, 16, 20, 24, 32, 48]
radii:
  control: 8
  panel: 16
  badge: 4
motion:
  easing_enter: "cubic-bezier(0.16, 1, 0.3, 1)"
  easing_wipe: "cubic-bezier(0.65, 0, 0.35, 1)"
  duration_ui_ms: 220
---

## Visual Direction & Product Posture

**Domain World:** SwissTopo Dufour/Siegfried mountain sheets, Survey of India foothill relief plates, Felt spatial cartography, and architectural field instrumentation.

**Memorable Thing:** A **Full-Viewport Spatial Atlas Stage (`100vw × 100dvh`)** offering seamless switching between a continuous world-space NW Lambertian **2D Atlas** and a lazy-loaded **Three.js WebGL2 `3D Relief`** canvas (`ProceduralSurfaceField` custom GLSL contours, selectable summit beacons, single-pointer orbit/zoom buttons, keyboard `Arrows`/`0`–`2` shortcuts, and `prefers-reduced-motion` support)—overlaid by a detached floating frosted-vellum Expedition Dossier, segmented Omnibox Dock, and interactive SVG Topographic Horizon Silhouette with WCAG 2.2 AA (`--border-control >= 3:1`, `44px` touch) precision. Zero Streamlit dependency, zero boxed dashboard panes.

## Typography Decisions

- **Display (`Newsreader`):** Optical high-contrast editorial serif (`500`, `600`, `700` + `italic`) for landmark titles (`Kasauli Peak`), location mastheads (`Kasauli Ridge`), and welcome editorial headlines—bringing National Geographic / Monocle field-monograph stature without generic geometric sans sameness.
- **Body & UI (`Source Sans 3`):** Crisp humanist sans at `16px` base size and `14px` scannable UI metadata with `1.45`–`1.5` line height.
- **Spatial & Telemetry Data (`JetBrains Mono`):** Reserved strictly with `font-variant-numeric: tabular-nums` for geodesic coordinates, distances (`1.76 km`), OSM identifiers (`node/9441531459`), elevation figures (`1,908 m`), and runtime metrics (`15 ms`).

## Palette & Surface Language

- **Living Terrain Canvas (`#EAECE6` Day / `#0C1310` Night):** Multi-band hypsometric terrain washes interpolated bilinearly across canvas tiles with crisp NW directional hillshade light/shadow luminance.
- **Floating Translucent Vellum (`rgba(250, 251, 248, 0.90)` / Obsidian `rgba(18, 28, 23, 0.90)`):** Detached architectural overlays (`16px` radius, `backdrop-filter: blur(18px)`) anchored cleanly above the relief stage with deliberate perimeter margins (`16px`), crisp `1px` hairlines, and collapsible dossier ergonomics.
- **Safety-First Semantic Coding:** Public (`#186C3B`), Permissive (`#965810`), Restricted (`#A82E24`), and Unverified (`#4B5953`) always combine color with explicit text and SVG icons.

## Architectural & Anti-Clutter Invariants

1. **Map-First Edge-to-Edge Viewport:** The interactive map canvas fills 100% of desktop height & width underneath detached floating command, dossier, layer, compass telemetry, and elevation horizon instruments; desktop users can collapse/expand the Dossier sheet anytime to inspect pure panoramic terrain.
2. **Editorial Hairline Typography Over Box Clutter:** Place entries avoid nested white micro-boxes inside micro-boxes; elevation metrics and mountain safety advisories render with clean typographic rules and an accent vertical rule.
3. **Honest Candidate Accounting:** Five pill tabs (`Eligible`, `Deferred`, `Quarantined`, `Uncertain`, `Funnel`) keep all 10 completeness stages and quarantined/uncertain controls transparently accessible.
4. **Offline-Resilient 3D Relief:** Real-time per-tile heightfield normals and continuous isoline contours ensure full spatial beauty even completely offline with zero runtime CDN errors.
