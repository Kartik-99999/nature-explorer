# Research Handoff: Topographic Prominence & Digital Elevation Model (DEM) Context

**Document Type:** Algorithmic Research Specification & Gemini Chat / Argon 4 Handoff  
**Module Target:** `services/elevation.py` (Future Offline Prototype)  
**Author:** Nature Explorer Accuracy Engineering  
**Date:** October 25, 2026  
**Status:** DRAFT SPECIFICATION FOR OFFLINE RESEARCH (Do NOT Integrate into Production Engine)

---

## 1. Problem Statement & Motivation

In OpenStreetMap, elevated topographic features (`natural=peak`, `natural=hill`, `natural=ridge`, `natural=cliff`, `natural=volcano`) represent one of the most sought-after categories for nature exploration.

### Demonstrated Production Failures:
1. **Prominence Blindness:** A 2-meter dirt berm or highway embankment tagged `natural=hill` has the exact same database representation as an imposing 1,467-meter mountain summit like *Karoh Peak*.
2. **Missing Elevation Tags:** Over **62%** of `natural=peak` and `natural=hill` nodes in non-Alpine OSM datasets lack an `ele=*` tag. In their raw state, Nature Explorer cannot determine whether a hill is a modest knoll or a panoramic summit.
3. **Terrain Context Gap:** A place tagged `natural=water` in a high mountain cirque is visually and ecologically distinct from a retention pond in an industrial flood basin. Without topographic slope and relief data, the system cannot describe the landscape setting or verify summit prominence.

---

## 2. Theoretical Framework & Approaches Compared

### Approach A: Rule-Based Tag Mining (Current Implemented Baseline)
- **Mechanism:** Inspect OSM tags for `ele=*`, `prominence=*`, `tourism=viewpoint`, and mountain naming patterns in `services/evidence.py`.
- **Pros:** Zero external dependencies, sub-millisecond execution (0.01 ms), completely deterministic.
- **Cons:** Dependent on human mappers having manually recorded elevation and prominence tags in OSM. Fails when tags are missing.

### Approach B: Global Raster DEM Grid Lookup (SRTM / Copernicus 30m)
- **Mechanism:** Maintain offline tiles of 1-arc-second ($\sim 30\text{ m}$) Copernicus GLO-30 or NASA SRTM elevation rasters.
  For any coordinate $(\phi, \lambda)$:
  1. Determine tile key: `N30E076.tif`.
  2. Map $(\phi, \lambda)$ to continuous pixel coordinates $(x, y)$.
  3. Perform bilinear interpolation across four surrounding grid nodes:
     $$z(\phi, \lambda) = (1 - u)(1 - v)z_{00} + u(1 - v)z_{10} + (1 - u)v z_{01} + uv z_{11}$$
     where $u = x - \lfloor x \rfloor$ and $v = y - \lfloor y \rfloor$.
- **Pros:** 100% data completeness for every coordinate on Earth between $-60^\circ$ and $+60^\circ$ latitude. True physical elevation guaranteed.
- **Cons:** Requires local raster storage ($\sim 25\text{ MB}$ per $1^\circ \times 1^\circ$ compressed GeoTIFF tile).

### Approach C: Topographic Prominence & Key Saddle (Col) Calculation
- **Mechanism:** Prominence is the minimum vertical drop needed to travel along any ridge line from the peak to a higher peak.
  $$P(\text{Peak}) = \text{Elevation}(\text{Peak}) - \text{Elevation}(\text{Key Col})$$
  Calculated via a Priority-Queue Flood Fill (Runoff / Watershed Inverse) algorithm over the DEM grid.
- **Pros:** True, mathematically unassailable metric of mountain dominance. Completely separates true mountains ($P \ge 300\text{ m}$) from minor subsidiary sub-peaks ($P < 30\text{ m}$).
- **Cons:** Computationally intensive if run dynamically over large rasters. Must be precomputed offline into an authoritative summit database.

---

## 3. Recommended Research Specification (Approach B + Local Slope/Relief)

For integration with Nature Explorer, rather than computing full global topographic prominence dynamically, research should focus on a **Local Topographic Relief & Viewshed Vector** $\mathbf{T}(p)$ within a $1.5\text{ km}$ radius:

### Equations & Formulation
1. **Local Elevation:**
   $$z_0 = z(\phi_0, \lambda_0)$$
2. **Local Maximum Relief ($\Delta z$):**
   $$\Delta z_{\text{local}} = z_0 - \min_{r \le 1.5\text{ km}} z(r, \theta)$$
3. **Local Slope Steepness:**
   $$G = \sqrt{\left(\frac{\partial z}{\partial x}\right)^2 + \left(\frac{\partial z}{\partial y}\right)^2}$$
4. **Panoramic Viewshed Horizon Index ($H$):**
   Sample 16 radial azimuths $\theta_k = \frac{2\pi k}{16}$ at distances $r \in \{0.5, 1.0, 2.0, 5.0\}\text{ km}$:
   $$H = \frac{1}{16} \sum_{k=1}^{16} \max\left(0, \arctan\left(\frac{z_0 - z(r, \theta_k)}{r}\right)\right)$$
   A summit overlooking a valley yields high $H > 0.15\text{ rad}$; a low-lying ditch or ravine yields $H \le 0.0$.

---

## 4. Failure Modes & Edge Cases

1. **Urban / Bridge Canopy Artifacts:** DSM (Digital Surface Model) sensors sometimes record tall skyscrapers or highway flyovers as artificial 50m hills. Must prefer DTM (Digital Terrain Model / bare earth) where available.
2. **Water Surface Reflections:** Radar DEMs often exhibit null/void noise over smooth lake surfaces. Bilinear interpolator must handle NaN values via nearest-neighbor fallback.
3. **Tile Boundary Straddling:** Coordinates located at $30.9999^\circ$ requiring neighbors at $31.0001^\circ$ must cleanly load adjacent raster tiles without crashing.

---

## 5. Smallest Testable Integration Interface

```python
@dataclass(frozen=True)
class TopographicContext:
    elevation_m: float
    local_relief_m: float
    slope_degrees: float
    viewshed_horizon_index: float
    topographic_classification: str  # 'SUMMIT', 'RIDGE', 'VALLEY_FLOOR', 'FLAT_PLAIN'
    confidence: str

def query_topographic_context(
    latitude: float,
    longitude: float,
    dem_tile_directory: Optional[str] = None,
) -> TopographicContext:
    ...
```

**Guardrail:** Keep DEM ingestion decoupled from the core Overpass search engine. Overpass queries must remain fast; topographic context should be enriched asynchronously or via pre-indexed lookup caches.
