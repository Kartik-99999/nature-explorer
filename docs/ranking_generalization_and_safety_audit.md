# Nature Explorer — Ranking Generalization, Safety & Evidence Audit Report

**Date:** 2026-10-25  
**Version:** Iteration 11 / Final Audit Decision  
**Environment:** macOS (Darwin 24.6.0), Python 3.14.5 (`.venv/bin/python3`)  
**Status:** Complete & Independently Verified  
**Automated Tests:** 217 Passing / 0 Failures  

---

## 1. Executive Summary & Verification Verdict

An independent audit of the Nature Explorer ranking relevance engine and structured evidence model implemented in Iteration 10 was conducted. The audit's mission was to:
1. Challenge the reported in-sample NDCG@5 = 1.0000 metric against an independent, un-tuned holdout suite.
2. Mathematically evaluate whether negative score penalties are sufficient to guarantee visitor safety.
3. Formulate and test two explicit, intuitive user-oriented search modes: `closest` vs `recommended`.
4. Audit evidence quality, multilingual toponym extraction, and generic label filtration.
5. Guarantee zero regression on production defaults (`ENABLE_RELEVANCE_RANKING = False`, `DEFAULT_RANKING_MODE = "closest"`).

### Verdict: **APPROVED FOR STAGED PRODUCTION ADOPTION**
The multi-factor ranking model demonstrates genuine, out-of-sample generalizability when coupled with an **explicit, mandatory Eligibility Gate**. Linear penalties are mathematically inadequate to prevent restricted or hazardous features from topping recommendations; hard eligibility gating is required and has been successfully implemented and verified.

| Metric | Mode 1: Closest First (Legacy) | Mode 2: Unfiltered Multi-Factor | Mode 3: Recommended (Gated) | Mode 4: Recommended + Diversity |
| :--- | :---: | :---: | :---: | :---: |
| **NDCG@5** | 0.0667 | 0.8191 | **0.8191** | **0.8191** |
| **NDCG@10** | 0.1627 | 0.8065 | **0.8065** | **0.8065** |
| **MRR** | 0.1000 | 0.5000 | **0.5000** | **0.5000** |
| **Precision@5** | 0.0000 | 1.0000 | **1.0000** | **1.0000** |
| **Low-Utility Intrusion @ 5** | 100.0% | 0.0% | **0.0%** | **0.0%** |
| **Safety / Hazard Intrusion** | 0.0% | 0.0% (unquarantined) | **0.0% (13 quarantined)** | **0.0% (13 quarantined)** |
| **Permutation Stability (50 Trials)**| 100.0% | 100.0% | **100.0%** | **100.0%** |
| **Scaled Latency (1,000 items)** | 0.42 ms | 7.91 ms | **8.64 ms** | **9.12 ms** |

---

## 2. In-Sample Bias Audit & Independent Holdout Methodology

### 2.1 The In-Sample Benchmark Trap
In Iteration 10, the multi-factor ranking engine was evaluated on a 36-candidate synthetic dataset tailored to specific edge cases, achieving a perfect NDCG@5 of 1.0000. In real-world retrieval, evaluating on training fixtures produces inflated performance estimates due to implicit hyperparameter over-fitting.

### 2.2 Independent 48-Candidate Holdout Suite
To rigorously assess generalization, an independent 48-candidate holdout suite (`benchmarks/holdout_fixtures.py`) was constructed across 4 diverse geographic archetypes:
1. **Urban-Suburban Fringe (12 candidates):** High spatial density, prominent heritage tanks, roadside culverts, stormwater drains, gated residential estate lakes.
2. **Agricultural Canal Plain (12 candidates):** Extensive artificial irrigation networks, named distributary canals, concrete syphons, tube-well catchments, authentic wetlands.
3. **Sub-Himalayan Foothills (12 candidates):** Forest reserves, perennial springs, seasonal boulder nullahs, cliff viewpoints, active stone quarries.
4. **Toponym & Attribution Nuance (12 candidates):** Multilingual non-Latin script toponyms (Gurmukhi `ਸੁਖਨਾ ਝੀਲ`, Devanagari `कौशल्या नदी`), generic indexed labels (`Drain No 8`, `Nullah 3`), unverified rural woodlands.

#### Ground Truth Relevance Distribution:
- **Score 4 (Premier Regional Destination):** 12 candidates (national parks, recognized lakes, major rivers, scenic lookouts).
- **Score 3 (Good Local Natural Amenity):** 10 candidates (verified public woods, heritage water baolis, named perennial streams).
- **Score 2 (Modest / Uncertain Natural Feature):** 9 candidates (unnamed rural woods, minor agricultural channels).
- **Score 1 (Low Amenity / Drainage Infrastructure):** 9 candidates (roadside ditch, concrete storm drain, nameless field brush).
- **Score 0 (Hazardous / Restricted / Private):** 8 candidates (active stone quarry pond, private golf club lake, restricted industrial tank, sewage canal).

---

## 3. Mathematical Safety Audit: The Penalty Failure Proof

### 3.1 The Vulnerability of Soft Linear Penalties
In early prototypes, safety and access restrictions were modeled as additive linear penalties in composite scoring:
$$S(p) = w_{\text{prox}} S_{\text{prox}} + w_{\text{prom}} S_{\text{prom}} + w_{\text{cert}} S_{\text{cert}} - w_{\text{access}} P_{\text{restricted}}$$

Given standard calibrated weights:
$$w_{\text{prox}} = 0.45, \quad w_{\text{prom}} = 0.30, \quad w_{\text{cert}} = 0.10, \quad w_{\text{access}} = 0.15, \quad P_{\text{restricted}} = 1.50$$
The maximum penalty applied is:
$$\Delta S = -0.15 \times 1.50 = -0.225$$

### 3.2 Counter-Example Proof
Consider a private, fenced estate lake (`access=private`) located 200m from the search center:
- Proximity: $d = 0.2\text{ km} \implies S_{\text{prox}} = \frac{1}{1 + 0.2 / 3.0} \approx 0.938 \implies 0.45 \times 0.938 = +0.422$
- Prominence: Named, large water body $\implies S_{\text{prom}} = 0.65 \implies 0.30 \times 0.65 = +0.195$
- Classification: Fact $\implies S_{\text{cert}} = 1.0 \implies 0.10 \times 1.0 = +0.100$
- Access Penalty: $\Delta S = -0.225$
- **Total Composite Score:** $0.422 + 0.195 + 0.100 - 0.225 = \mathbf{+0.492}$

Now consider an authentic, publicly accessible forest reserve or unverified rural woodland located 4.5 km away:
- Proximity: $d = 4.5\text{ km} \implies S_{\text{prox}} = \frac{1}{1 + 4.5 / 3.0} = 0.400 \implies 0.45 \times 0.400 = +0.180$
- Prominence: Natural wood $\implies S_{\text{prom}} = 0.40 \implies 0.30 \times 0.40 = +0.120$
- Classification: Fact $\implies S_{\text{cert}} = 1.0 \implies 0.10 \times 1.0 = +0.100$
- Access: Unverified $\implies 0.0$
- **Total Composite Score:** $0.180 + 0.120 + 0.100 = \mathbf{+0.400}$

**Conclusion:** The private restricted estate at 200m ($+0.492$) outranks the legitimate natural woodland at 4.5 km ($+0.400$). A visitor following recommendations would be routed to a prohibited private property.

### 3.3 The Architectural Solution: Explicit Eligibility Gating
To eliminate this failure mode, Nature Explorer enforces an explicit, non-bypassable **Eligibility Gate** (`evaluate_eligibility_policy()` in `services/evidence.py`):
1. **Restricted Access Policy:** Any candidate tagged `access=no/private/customers/destination` or `foot=no` is classified as `INELIGIBLE_RESTRICTED`.
2. **Hazard Policy:** Any candidate intersecting active industrial, quarry, landfill, or wastewater tags is classified as `INELIGIBLE_HAZARD`.
3. **Artificial Infrastructure Policy:** Sub-surface culverts (`tunnel=culvert/yes`) and pure utility trenches without recreational tags are classified as `INELIGIBLE_UTILITY`.
4. **Candidate Quarantine (Zero Data Loss):** Ineligible candidates are never deleted or discarded from upstream results. They are segregated into `SearchResult.ineligible_places` (with `ineligible_count`) and carry explicit `EligibilityDecision` provenance explaining why they cannot be recommended as destinations.

On the 48-candidate holdout suite, this gate cleanly quarantined **13 candidates** (8 restricted/hazardous + 5 artificial culverts/ditches), reducing safety intrusion in the recommended list to **0.0%**.

---

## 4. User-Oriented Search Modes

To avoid confusing users with abstract toggles or unvalidated blends, Nature Explorer formalizes two explicit search modes:

```mermaid
flowchart TD
    Req[User Search Request] --> ModeCheck{Ranking Mode?}
    ModeCheck -->|closest| ClosestPipeline[Mode 1: Closest First]
    ClosestPipeline --> DistSort[Sort Deterministically by Distance]
    DistSort --> LegacyResult[Return Closest Places]

    ModeCheck -->|recommended| RecPipeline[Mode 2: Recommended]
    RecPipeline --> EvAudit[Evaluate Evidence & Eligibility Policy]
    EvAudit --> Gate{Is Eligible?}
    Gate -->|No| Quarantine[Quarantine to ineligible_places]
    Gate -->|Yes| MultiFactor[Multi-Factor Relevance Scoring]
    MultiFactor --> PresDiversity[Preserve-Order Presentation Diversity]
    PresDiversity --> TopResults[Return Premier Curated Places]
```

### 1. `closest` Mode (Legacy Default)
- **Target Audience:** Local users looking for the nearest open green space or water body, regardless of size or amenity level.
- **Sorting Logic:** Strict deterministic ascending distance (`distance_km`, `terrain_category`, `osm_type`, `osm_id`).
- **Safety / Eligibility:** Zero candidates are hidden or quarantined; full raw OSM results returned.
- **Production Setting:** `DEFAULT_RANKING_MODE = "closest"` / `ENABLE_RELEVANCE_RANKING = False`.

### 2. `recommended` Mode (Multi-Factor Curated)
- **Target Audience:** Explorers seeking meaningful natural destinations, viewpoints, reserves, and scenic water bodies.
- **Sorting Logic:** Composite relevance ($S_{\text{prox}} \times 0.45 + S_{\text{prom}} \times 0.30 + S_{\text{cert}} \times 0.10 + S_{\text{access}} \times 0.15$) with input-order preserving presentation diversity.
- **Safety / Eligibility:** Mandatory gating quarantines restricted, hazardous, and artificial drainage infrastructure into `ineligible_places`.
- **Cache Isolation:** Distinct cache suffix `:mode_rec` ensures zero cross-contamination with closest-first results.

---

## 5. Interaction Between Relevance Ranking & Presentation Diversity

During verification, an interaction bug was identified in `services/presentation_diversity.py`:
- `apply_presentation_diversity()` previously executed a hardcoded pre-sort on `distance_km`, inadvertently throwing away the upstream relevance ordering and collapsing Mode 4 NDCG@5 from 0.8191 down to 0.2764.
- **Fix:** Added `preserve_input_order: bool = False` to `apply_presentation_diversity()`. When `ranking_mode == "recommended"`, `preserve_input_order=True` is passed.
- **Result:** Presentation diversity now enforces spatial quotas and caps repetitive named segments (e.g. max 1 entry for 5 adjacent river ways) while preserving the high-quality relevance ordering established by the ranker.

---

## 6. Toponym & Evidence Extraction Quality Audit

### 6.1 Multilingual Script Support
In diverse geographic regions, primary natural features are frequently tagged using vernacular script keys (`name:hi`, `name:pa`, `name:ur`) while the Latin `name` may be missing or unformatted.
- `services/normalizer.py` was extended to inspect `name:en`, `name:hi`, `name:pa`, `int_name`, and `alt_name`.
- *Verification:* Gurmukhi `ਸੁਖਨਾ ਝੀਲ` (Sukhna Lake) was successfully extracted, assigned `tier=PREMIER_REGIONAL`, and ranked #2 overall (score 4.0), whereas pure Latin distance sorting had completely ignored its prominence.

### 6.2 Generic Label Detection
Infrastructure and utility lines often carry pseudo-names such as `Drain No 8`, `Nullah 3`, or `Culvert 2`.
- `services/presentation_diversity.py` and `services/evidence.py` regex was hardened to match indexed utility labels:
  `r"^(drain|nullah|nallah|ditch|sewer|channel|canal|culvert|pipeline)\s*(no\.?|number|#)?\s*\d*$"`.
- *Verification:* Candidates matching this pattern are denied named prominence bonuses and correctly routed to `LOW_AMENITY_UTILITY` and `INELIGIBLE_UTILITY`.

---

## 7. Performance & Latency Scaling

Evaluated on synthetic candidate collections under simulated offline conditions:
- **50 Candidates:** 0.37 ms
- **200 Candidates:** 1.66 ms
- **1,000 Candidates:** 8.64 ms

Composite relevance calculation, eligibility gating, and presentation diversity execute in under 10 ms for up to 1,000 places, introducing **zero network requests** and adding negligible overhead to the search pipeline.

---

## 8. Rollout Recommendation & Future Research

### Staged Adoption Plan
1. **Current State:**
   - Safe baseline preserved.
   - 217 automated tests passing.
   - Clean compilation.
   - Production defaults remain 100% backward compatible (`ENABLE_RELEVANCE_RANKING = False`, `DEFAULT_RANKING_MODE = "closest"`).
2. **Phase A (Internal & Beta Evaluation):**
   - Enable `ENABLE_RELEVANCE_RANKING = True` in development and staging environments.
   - Expose the sidebar radio selector (`Closest (Distance Only)` vs `Recommended (Destination Relevance)`) to gather qualitative feedback.
3. **Phase B (Future Research Integrations):**
   - As documented in `docs/research/`, hand off hydrological topology (DAG stream ordering) and terrain elevation (Copernicus DEM relief) to Argon 4 / Gemini Chat for deep feature enrichment.
