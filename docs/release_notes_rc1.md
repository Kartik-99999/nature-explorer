# Nature Explorer — Release Candidate 1 (v0.2.0-rc1) Release Notes

**Date / Timestamp:** 2026-10-26T21:11:00+05:30  
**Target Release:** Release Candidate 1 (`v0.2.0-rc1`)  
**Release Classification:** **READY FOR CONTROLLED LOCAL TRIAL**  
**Automated Tests:** **267 passed** across 27 modules (0 failures, 100% offline)  
**Compilation:** Clean across all packages (`app.py`, `config`, `models`, `nature_fast`, `services`, `tests`, `benchmarks`)  

---

## 1. Executive Summary & Capabilities Overview

Nature Explorer v0.2.0-rc1 represents a major milestone in reliable, resilient nearby nature discovery. Moving beyond initial prototypes, this release candidate integrates:
1. **The NATURE-FAST Resilient Search Architecture:** Shared 30-second wall-clock bounds, request budgets, thread-safe circuit breakers, and two-tier L1/L2 caching.
2. **Candidate Completeness Funnel:** Eliminates the silent loss of extended rivers, lakes, and forests through bounding-box minimum-distance lower bounds, while maintaining strict 7-stage accounting.
3. **Unified Mandatory Eligibility Policy:** Guarantees that hazardous industrial facilities (quarries, landfills, wastewater treatment) and private restricted land are quarantined unconditionally across **both** ranking modes.
4. **Dual User Ranking Modes:** Closest First (legacy distance-only, default) and Recommended (multi-factor relevance, opt-in) with 0 policy violations on independent holdout benchmarks.
5. **Safe On-Demand Single-Element Geometry Resolution:** Allows users to query the exact physical boundaries of uncertain candidates without automated background polling, rate limit violations, or concurrent query storms.
6. **Presentation Diversity:** Capped-affinity re-ranking to prevent repetitive segments of long rivers or large woodlands from crowding out distinct biomes.

---

## 2. Release Changelog & Implemented Fixes

### A. Core Discovery & Architecture
- **NATURE-FAST Engine (`nature_fast/engine.py`):**
  - Shared 30s monotonic wall-clock deadline (`SEARCH_DEADLINE_SECONDS=30`).
  - Strict 5-call upstream HTTP request cap per search (`SEARCH_MAX_UPSTREAM_REQUESTS=5`).
  - Two-tier caching: L1 exact-match cache and L2 superset-radius category cache with local geodesic re-filtering.
  - Thread-safe circuit breaker (`CLOSED`/`OPEN`/`HALF_OPEN`) with 4-failure threshold and 45s cooldown.
  - Transparent error surfacing: Upstream failures and timeouts are never masked as "empty results".

### B. Candidate Completeness & Spatial Accuracy
- **Candidate Completeness Funnel (`models/completeness.py`, `services/search.py`):**
  - Rescues extended rivers, lakes, and woodlands whose centroids lie outside the query radius, but whose bounding boxes intersect the search perimeter (`EXTENDED_GEOMETRY_INTERSECTING`).
  - Added registered terrain definitions for freshwater springs (`natural=spring`) and untyped natural water (`natural=water`).
  - Preserves 7 conservation invariants verifying zero silent drops across the entire funnel.
- **Truthful Distance Semantics (`services/distance.py`, `models/place.py`):**
  - Explicit differentiation of 6 spatial inclusion statuses: `VERIFIED_INSIDE`, `EXTENDED_GEOMETRY_INTERSECTING`, `BOUNDARY_UNCERTAIN`, `UNCERTAIN_CACHE_REUSE`, `VERIFIED_OUTSIDE`, and `RESOLVED_INSIDE`/`RESOLVED_OUTSIDE`.
  - Replaced misleading distance clamping (`min(distance, radius)`) with truthful centroid and bounding-box minimum distance lower bounds.

### C. Ranking Modes & Eligibility Consistency
- **Cross-Mode Eligibility Partitioning (`services/ranking.py`):**
  - Extracted `partition_by_eligibility()` as an independent, deterministic pure function.
  - Enforced eligibility evaluation before ranking mode branching in `services/search.py`.
  - Quarantines active quarries, industrial wastewater sites, private estates, and artificial utility ditches in both modes.
  - Surfaced unverified access features transparently with honest cautionary notices rather than false exclusion.
- **Dual Ranking Modes (`config/settings.py`, `app.py`):**
  - **Closest First:** Preserves 100% legacy distance ascending order among eligible candidates.
  - **Recommended Mode:** Multi-factor relevance scoring balancing proximity decay (half-decay 3km), natural prominence, classification evidence certainty, and access verification tier.
  - Evaluated on 48 independent holdout candidates: **0 policy violations in both modes**.

### D. Safe On-Demand Geometry Resolution
- **Geometry Resolver (`services/geometry_resolver.py`):**
  - User-triggered action for resolving one candidate at a time.
  - Thread-safe execution lock (`GLOBAL_PROBE_LOCK`) preventing concurrent probe storms.
  - Circuit breaker awareness: Rejects probes if upstream circuit is `OPEN`.
  - Relation complexity guard: Rejects regional relations spanning $>25\text{ km}$ to prevent payload bloat.
  - Inconclusive safety: Failed or declined probes retain candidates in the uncertainty list and explain limitations without assuming features are outside.

---

## 3. Experimental Features Labeling

The following features are experimental and controlled by explicit feature flags:

| Feature | Flag | Default | Status |
|---|---|---|---|
| **Presentation Diversity** | `ENABLE_PRESENTATION_DIVERSITY` | `false` | Experimental / Validated |
| **Relevance Ranking Engine** | `ENABLE_RELEVANCE_RANKING` | `false` | Experimental / Validated |
| **Default Ranking Mode** | `DEFAULT_RANKING_MODE` | `closest` | Stable (`closest`) |
| **Geometric Identity Resolution** | `ENABLE_GEOMETRIC_IDENTITY_RESOLUTION` | `false` | **Disabled / Deprecated** |
| **Hydrological Topology Prototype** | *Not integrated* | N/A | **Isolated Research Prototype** |

> [!NOTE]
> `ENABLE_GEOMETRIC_IDENTITY_RESOLUTION` (disjoint-set spatial-grid clustering) is intentionally kept **disabled** due to confirmed false merges across intersecting waterways and the requirement for heavier Overpass queries (`out body center bb;`).
> The Hydrological Topology Graph Prototype (`research/hydrology_prototype.py`) is intentionally isolated from the production search pipeline pending dedicated Overpass infrastructure.

---

## 4. Disclaimers & Known Limitations

> [!CAUTION]
> **Important Safety Disclaimers:**
> 1. **No Guarantee of Legal Access:** OpenStreetMap data is contributed by volunteers. The presence of an OSM natural feature does not constitute a legal right of way, permission to enter, or public easement.
> 2. **No Guarantee of Trail Suitability or Physical Safety:** Nature Explorer does not assess trail conditions, steep cliffs, flash flood hazards, wildlife dangers, or cellular network availability.
> 3. **Seasonal Hydrological Variation:** Streams, seasonal rivulets, and waterfalls in North India are subject to monsoon cycles. A mapped waterfall or stream may be dry in summer or hazardous during peak monsoon.
> 4. **Public Mirror Capacity:** The default Overpass mirror (`overpass-api.de`) is a community-funded shared infrastructure. Heavy usage will trigger rate limits (HTTP 429).

---

## 5. Rollback Procedures

If an issue occurs in a staging or trial deployment, execute the following concise rollback steps:

1. **Revert Ranking Mode to Pure Distance:**
   ```bash
   export DEFAULT_RANKING_MODE=closest
   export ENABLE_RELEVANCE_RANKING=false
   ```
2. **Disable Presentation Diversity:**
   ```bash
   export ENABLE_PRESENTATION_DIVERSITY=false
   ```
3. **Restart the Streamlit Application:**
   ```bash
   streamlit run app.py
   ```
   Restarting immediately flushes in-memory query caches and resets search execution to pure distance ordering with safety gating.

---

## 6. Verification Summary

| Test / Check | Command | Result |
|---|---|---|
| **Full Automated Test Suite** | `pytest tests/ -v` | **267 passed** in 5.29s (27 modules) |
| **Clean-Install in Fresh Venv** | `pip install -r requirements.txt && pytest tests/ -q` | **267 passed** in 5.61s |
| **Local Streamlit Startup** | `streamlit run app.py --server.headless true` | **Running successfully** (Port 8509) |
| **Python Syntax & Bytecode** | `python -m compileall app.py config models ...` | **Exit code 0** (No compilation errors) |
| **NATURE-FAST Engine Benchmark** | `python benchmarks/benchmark_nature_fast.py` | **Exit code 0** (8/8 scenarios verified) |
| **Candidate Completeness Benchmark** | `python benchmarks/evaluate_candidate_completeness.py` | **Exit code 0** (7/7 invariants hold) |
| **Ranking Modes Holdout Benchmark** | `python benchmarks/evaluate_ranking_modes.py` | **Exit code 0** (48 candidates, 0 violations) |
| **Credentials & Paths Scan** | `Path & Credential Scan` | **Zero credentials or local paths in source** |
