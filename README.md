# Nature Explorer

Nature Explorer is a nearby nature discovery platform designed to help users discover natural features (rivers, streams, lakes, ponds, waterfalls, hills/peaks, forests, and beaches) within a configurable radius of any geographic location, with initial focus on North India (Punjab, Haryana, Chandigarh, Himachal Pradesh, and adjacent Himalayan foothills).

---

## Current Status: Standalone Cartographic Atlas & WebGL 3D Relief Stage

- **Automated Test Suite:** **337 passing Python tests** (`pytest tests/`) plus **9 TypeScript/Vitest unit tests** (`frontend/tests/atlas.test.ts`, 0 failures, 100% offline).
- **Standalone Spatial Web Platform (`web/` & `frontend/`):** Starlette ASGI API serving a zero-CDN TypeScript, Leaflet, **lazy-loaded Three.js WebGL2 (`3D Relief`)**, and Pretext Field Atlas (compiled to `web/static/`) with **2D Atlas ↔ 3D Relief** switching, GLSL hillshaded contour terrain, single-pointer/keyboard camera controls, and atomic Day Paper / Night Slate themes.
- **Core Discovery & Regional Hybrid Routing:** Headless search engine, terrain predicate registry, **NATURE-FAST** 30s budget / 5-call request cap / circuit breaker / L1+L2 caching, and opt-in **Hybrid Offline SQLite Routing** (`services/hybrid_search.py` over `data/osm/indexed/kalka_morni_nature.db`) with strict 4-way coverage distinction (`FULL_COVERAGE`, `PARTIAL_COVERAGE`, `OUT_OF_COVERAGE`, `LOCAL_INDEX_UNAVAILABLE`).
- **Topographic & Hydrological Engineering:** Verified/converted OSM elevation parser (`services/terrain_elevation.py`) distinguishing mapped `ele` measurements from ordinal local elevation rank (`Local Elevation Rank`), mandatory mountain hazard advisories, candidate-completeness 7-invariant funnel accounting, shared pre-ranking eligibility quarantine, and isolated hydrology topology research prototype (`research/hydrology_prototype.py`).
- **Dual Ranking Modes:** User-selectable ranking modes in UI:
  - **Closest First (Default):** Legacy distance-only ascending sorting among eligible candidates.
  - **Recommended (Opt-in):** Evidence-aware multi-factor relevance ranking balancing proximity decay, natural prominence, classification certainty, and access verification.
- **Safe On-Demand Geometry Resolution:** User-triggered single-element geometry probe (`POST /api/geometry/resolve`) guarded by circuit breaker state, concurrency locks, 5s query timeouts, 1MB response limits, and relation complexity guards (>25km span declined).
- **Presentation Diversity & 503 Recovery:** Capped-affinity re-ranking preventing long rivers/forests from monopolizing top slots while keeping deferred candidates inspectable, plus context-aware HTTP `503` recovery actions (`Use Regional Offline SQLite` inside local bounds / `Explore Chandigarh Offline` outside bounds).

---

## Launching the Web Application

### 1. Prerequisites & Virtual Environment

Nature Explorer runs on Python 3.10+ (tested on Python 3.10 through 3.14).

```bash
# Clone or extract repository
cd nature-explorer

# Create and activate a clean virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install declared dependencies
pip install -r requirements.txt
```

### 2. Configure Environment (Optional)

Copy the environment template if custom Overpass endpoints or tuning parameters are needed:

```bash
cp .env.example .env
```

All configurations default to safe, production-tested values if `.env` is omitted.

### 3. Start the Cartographic Web Atlas (Standalone — No Streamlit)

The primary web interface runs as a self-contained Starlette ASGI API serving a custom TypeScript + Leaflet + **lazy-loaded Three.js WebGL2 (`3D Relief`)** + Pretext cartographic workbench (all fonts and map assets bundled offline in `web/static/`):

```bash
.venv/bin/python3 -m web
```

(`.venv/bin/python3 -m web.api` and `.venv/bin/uvicorn web.api:app --host 127.0.0.1 --port 8000` are also supported.)

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser and switch between **2D Atlas** and **3D Relief** in the top-right viewport control.

To typecheck, test, and rebuild frontend assets after editing `frontend/`:

```bash
cd frontend && npm install && npm run typecheck && npm test && npm run build
```

*(For legacy v0.2.0-rc1 compatibility, `streamlit run app.py` remains intact on port 8501.)*

---

## User-Facing Ranking Modes: Closest vs. Recommended

Nature Explorer provides two user-oriented ranking modes selectable via the sidebar and results toolbar:

| Dimension | Closest First (Default) | Recommended (Multi-Factor) |
|---|---|---|
| **Ordering Metric** | Pure ascending geodesic distance `(distance_km, center_distance_km)` | Composite weighted relevance score ($0.0 \to 1.0$) |
| **Ordering Factors** | Distance only | Proximity decay (35%), Prominence (30%), Classification Evidence (20%), Access (15%) |
| **Eligibility Policy** | **Identical**: Mandatory eligibility gate | **Identical**: Mandatory eligibility gate |
| **Hazard Quarantine** | Quarries, wastewater, private estates quarantined | Quarries, wastewater, private estates quarantined |
| **Unverified Access** | Retained with cautionary disclaimer | Retained with cautionary disclaimer |
| **Holdout NDCG@5** | 0.2764 | **0.8191** |
| **Holdout Precision@5** | 0.40 | **1.00** |
| **Policy Violations** | **0** | **0** |
| **Activation** | Default out-of-the-box mode | User toggle in sidebar / results view |

> [!IMPORTANT]
> **Core Architecture Invariant:** User-selected ranking mode alters result ordering **only**, never fundamental eligibility or safety policy. No mode exposes users to hazardous industrial facilities or restricted private land.

---

## Access & Safety Semantics

> [!WARNING]
> **OpenStreetMap data does not prove or guarantee legal right of access, trail suitability, or personal safety.**

The normalization and evidence evaluation services classify access conservatively:
- **`public` (Verified):** Tagged `access=yes`, `foot=yes`, or located in a public park/sanctuary.
- **`permissive`:** Tagged `access=permissive` or `foot=permissive` (owner tolerance, revocable).
- **`restricted` (Quarantined):** Tagged `access=private`, `access=no`, `access=customers`, or military/industrial. Quarantined into `ineligible_places` in both ranking modes.
- **`unknown` (Cautionary Notice):** Places lacking explicit access tags are classified as `access_status: "unknown"` with the notice:
  > *"Caution: Access status unverified in OpenStreetMap; entry conditions and legal right of way unknown."*
- Nature Explorer **never** presents an unknown feature as confirmed, publicly accessible, or safe.

---

## Distance Semantics & Six Spatial Inclusion Statuses

All distances represent minimum theoretical geodesic distance computed via the spherical Haversine formula ($R = 6371.0088\text{ km}$).

Because OpenStreetMap represents natural features using point nodes, center-calculated ways, and boundary relations, Nature Explorer explicitly differentiates six spatial statuses:

1. **`VERIFIED_INSIDE`:** Point node whose exact coordinates lie strictly within the search radius ($d \le r$).
2. **`EXTENDED_GEOMETRY_INTERSECTING`:** Linear or area feature (river, lake, forest) whose representative center lies outside the search radius, but whose bounding box intersects the search circle ($d_{\min} \le r$). Rescued from false exclusion and labeled with bounding-box distance lower bound.
3. **`BOUNDARY_UNCERTAIN`:** Feature whose center is marginally beyond the search radius ($r < d \le r + 100\text{m}$) where bounding box is unavailable. Retained in the Uncertain Candidates panel.
4. **`UNCERTAIN_CACHE_REUSE`:** Feature retrieved from a wider-radius cached query whose center exceeds the current search radius, but whose physical boundary may enter the radius. Quarantined in the Uncertain Candidates panel.
5. **`VERIFIED_OUTSIDE`:** Feature whose bounding box minimum distance strictly exceeds the search radius ($d_{\min} > r$). Safely excluded.
6. **`RESOLVED_INSIDE` / `RESOLVED_OUTSIDE`:** Features whose full vertex geometry was retrieved via on-demand resolution to establish ground-truth minimum vertex distance.

---

## Safe On-Demand Geometry Resolution

To prevent candidate starvation without launching speculative background queries or overwhelming the public Overpass server, Nature Explorer includes a **safe, on-demand geometry resolver**:

- **User-Triggered Only:** Geometry queries (`out geom;`) are executed only when the user explicitly clicks *"Resolve Boundary"* on a specific uncertain candidate.
- **Circuit Breaker Aware:** If the Overpass circuit breaker is `OPEN`, probes are rejected immediately without network requests (`CIRCUIT_OPEN`).
- **Global Concurrency Guard:** A thread lock (`GLOBAL_PROBE_LOCK`) enforces strictly serial execution, preventing concurrent probe storms.
- **Relation Complexity Guard:** Relations spanning $> 25\text{ km}$ are safely declined (`DECLINED_COMPLEXITY`) to avoid downloading megabyte-scale multi-polygon boundary networks.
- **Strict Query Bounds:** 5-second Overpass server timeout, 8-second socket timeout, and 1 MB response size ceiling.
- **In-Memory TTL Caching:** Validated probe results are cached for 1 hour (`GeometryProbeCache`).
- **Inconclusive Safety:** If a probe fails, times out, or is declined, the candidate remains in the uncertainty panel—it is never assumed to be outside or non-existent.

---

## Configuration & Feature Flags

All settings are configured via environment variables or `.env`:

### 1. Ranking Modes & Feature Flags
| Variable | Default | Description |
|---|---|---|
| `DEFAULT_RANKING_MODE` | `closest` | Default mode: `closest` (distance-only) or `recommended` (multi-factor) |
| `ENABLE_RELEVANCE_RANKING` | `false` | Global feature flag for multi-factor relevance ranking |
| `ENABLE_PRESENTATION_DIVERSITY` | `false` | Capped-affinity re-ranking to prevent repetitive segments |
| `ENABLE_HYBRID_SEARCH_ROUTING` | `false` | Routes verified in-coverage coordinates to `data/osm/indexed/kalka_morni_nature.db` |
| `ENABLE_TOPOGRAPHIC_ELEVATION_BADGES` | `false` | Adds verified OSM elevation badges, ordinal local rank, and mountain advisories |
| `ENABLE_GEOMETRIC_IDENTITY_RESOLUTION`| `false` | Experimental OSM way clustering (strictly disabled) |
| `HOST` | `127.0.0.1` | Bind host for standalone ASGI server (`python3 -m web`) |
| `PORT` | `8000` | Bind port for standalone ASGI server (`python3 -m web`) |

### 2. Relevance Scoring Parameters
| Variable | Default | Description |
|---|---|---|
| `RELEVANCE_HALF_DECAY_KM` | `3.0` | Distance at which proximity score drops to 0.5 |
| `RELEVANCE_WEIGHT_PROXIMITY` | `0.35` | Proximity factor weight |
| `RELEVANCE_WEIGHT_PROMINENCE`| `0.30` | Natural prominence factor weight |
| `RELEVANCE_WEIGHT_EVIDENCE` | `0.20` | Classification certainty factor weight |
| `RELEVANCE_WEIGHT_ACCESS` | `0.15` | Access verification factor weight |

### 3. NATURE-FAST Engine Parameters
| Variable | Default | Description |
|---|---|---|
| `SEARCH_DEADLINE_SECONDS` | `30` | Wall-clock deadline for entire search orchestration |
| `OVERPASS_TIMEOUT_SECONDS` | `12` | Upstream server and client request timeout |
| `OVERPASS_MAX_RETRIES` | `1` | Max retries for transient 503/429 errors per stage |
| `SEARCH_MAX_UPSTREAM_REQUESTS`| `5` | Upstream HTTP request budget cap across all stages |
| `SEARCH_CACHE_TTL_SECONDS` | `900` | In-memory cache TTL (15 minutes) |
| `SEARCH_CACHE_MAX_ENTRIES` | `512` | Max entries in L1/L2 cache |
| `CIRCUIT_BREAKER_FAILURE_THRESHOLD`| `4` | Consecutive failures before tripping OPEN |
| `CIRCUIT_BREAKER_COOLDOWN_SECONDS`| `45` | Cooldown period before half-open probe |

---

## Supported Terrain Categories

| Terrain Category | ID | Predicate Logic (OSM Tags) | Element Types |
|---|---|---|---|
| **Rivers** | `rivers` | `waterway=river` | `way`, `relation` |
| **Streams & Brooks** | `streams` | `waterway=stream` OR `waterway=brook` | `way` |
| **Lakes & Reservoirs** | `lakes` | (`natural=water` AND `water=lake`) OR `water=lake` OR `landuse=reservoir` OR `natural=water` (untyped) | `way`, `relation` |
| **Ponds** | `ponds` | (`natural=water` AND `water=pond`) OR `water=pond` | `way`, `relation` |
| **Freshwater Springs** | `springs` | `natural=spring` | `node` |
| **Waterfalls** | `waterfalls` | `waterway=waterfall` OR `natural=waterfall` | `node`, `way` |
| **Hills & Peaks** | `hills_peaks` | `natural=peak` OR `natural=hill` OR `natural=ridge` OR `natural=cliff` OR `mountain_pass=yes` | `node`, `way` |
| **Forests & Woodlands** | `forests` | `natural=wood` OR `landuse=forest` | `way`, `relation` |
| **Beaches & Riverbanks**| `beaches` | `natural=beach` | `way`, `relation`, `node` |

---

## Troubleshooting Upstream Overpass Issues

1. **HTTP 429 ("Too Many Requests"):** The Overpass server has throttled your client IP. Nature Explorer automatically respects `Retry-After` headers up to 60 seconds and serves cached superset data if available.
2. **HTTP 504 / Timeouts:** In dense mountainous areas (e.g. Shimla or Dharamshala), broad multi-category queries may exceed server time limits. Nature Explorer automatically breaks the query into staged single-category requests within the 30-second budget.
3. **Circuit Breaker Open Banner:** If 4 consecutive network requests fail, the circuit breaker opens to prevent UI freezes. The app displays cached data and recovers automatically after a 45-second cooldown.
4. **Partial Results Alert:** If certain categories time out while others succeed, Nature Explorer returns all retrieved features, displaying a diagnostic notice detailing which categories completed vs failed.

---

## Feature-Flag Rollback Procedure

If unexpected behavior occurs in a staging or trial deployment:

1. **Revert Ranking Mode to Pure Closest:**
   ```bash
   export DEFAULT_RANKING_MODE=closest
   export ENABLE_RELEVANCE_RANKING=false
   ```
2. **Disable Experimental & Diversity Flags:**
   ```bash
   export ENABLE_PRESENTATION_DIVERSITY=false
   export ENABLE_HYBRID_SEARCH_ROUTING=false
   export ENABLE_TOPOGRAPHIC_ELEVATION_BADGES=false
   ```
3. **Reset Cache and Restart:**
   Restart the ASGI process (`.venv/bin/python3 -m web`). All in-memory caches will be cleared, and searches will operate in legacy distance-sorted live mode with mandatory safety gating.

---

## Known Limitations

- **OSM Data Incompleteness:** Natural features in rural or remote regions may lack local names, access metadata, or detailed geometries.
- **Seasonal Hydrology:** Streams, waterfalls, and seasonal nullahs may be dry during post-monsoon or summer months; OSM tags do not reflect real-time water flow.
- **Center vs. Boundary Distances:** For very large nature reserves or long rivers without geometry resolution, distance is calculated to the center point.
- **Public Mirror Availability:** The public Overpass API instance (`overpass-api.de`) is a shared community resource subject to variable load. For production-scale high-concurrency deployments, a dedicated local Overpass instance or Docker mirror is recommended.
