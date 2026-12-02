# Geometry-Aware Identity Resolution — Integration Proposal & Architecture Specification

**Document Version:** 1.1.0 (Audited & Adversarially Corrected)  
**Status:** SPECIFICATION AUDITED / EXPERIMENTAL VALIDATION  
**Author:** Nature Explorer Reliability, QA & Spatial Algorithm Engineering  
**Target:** Nature Explorer / NATURE-FAST Engine  
**Companion Artifacts:**  
- Research Foundation: [`docs/research/geometry_aware_identity_resolution.md`](geometry_aware_identity_resolution.md)  
- Adversarial Synthetic Fixtures: [`benchmarks/adversarial_fixtures.py`](../../benchmarks/adversarial_fixtures.py)  
- Evaluation Harness: [`benchmarks/evaluate_adversarial.py`](../../benchmarks/evaluate_adversarial.py)  
- Regression Test Suite: [`tests/test_adversarial_resolution.py`](../../tests/test_adversarial_resolution.py)  

---

## 1. Executive Summary & Audit Discoveries

### 1.1 The Result Monopolization Problem
In OpenStreetMap, continuous natural linear features (such as rivers like the *Ghaggar River*) and large woodlands are cataloged as dozens or hundreds of discrete `way` segments. Because the baseline deduplication in `services/search.py` strictly deduplicates by `(osm_type, osm_id)`, every segment is retained. When sorted by distance from the user's origin, multiple segments of 1 or 2 nearby features monopolize 60% to 80% of top display slots ($k=10, 20$), starving out other distinct biomes.

### 1.2 Specification Audit Discoveries
A rigorous audit of the initial identity-resolution specification revealed critical architectural constraints:
1. **The Overpass Payload vs. Topology Trade-off:**
   - `out tags center;` provides no bounding boxes, node IDs, or endpoints.
   - `out tags center bb;` provides bounding boxes but **lacks way node IDs**, meaning shared-junction connectivity cannot be proven, and vector alignment ($\cos(\theta)$) cannot be calculated.
   - `out body center bb;` provides way node IDs (`nodes: [...]`) and relation members (`members: [...]`), allowing shared endpoint node matching, but does not provide node coordinates (so orientation tangents remain impossible without full `geom`).
2. **Parallel Bbox Overlap Hazard:**
   Parallel waterways (e.g. twin distributaries or a canal running alongside a river 100m away) can have overlapping bounding boxes. If bounding-box distance is used as a sole proximity indicator, parallel features will false-merge.
3. **Generic-Name Vulnerability:**
   Waterways named with generic terms (e.g. *"Nullah"*, *"Canal"*, *"Drain"*) will false-merge across different valleys if name equivalence does not explicitly filter out generic stop words.
4. **Connected-Component Transitivity Chaining:**
   Unchecked Union-Find transitivity ($A \sim B \land B \sim C \implies A \sim C$) can link an entire regional watershed or chain of forest parcels into one artificial super-cluster.

---

## 2. Comparison of Architectural Approaches

Before implementing complex graph clustering in production, two independent solutions must be evaluated:

| Architectural Dimension | Solution A: Identity Resolution (Clustering) | Solution B: Presentation Diversity (Re-ranking / Bucketing) |
| :--- | :--- | :--- |
| **Primary Mechanism** | Merges multiple `Place` records into a single consolidated cluster record with provenance tags. | Keeps all `Place` records distinct with original OSM IDs; applies maximal marginal diversity penalty or round-robin selection. |
| **OSM Data Integrity** | Modifies entity representation; risks false merges if heuristic fails. | **Zero risk of false merges.** Preserves 100% truthful OSM identities. |
| **Overpass Requirements** | Requires `out body center bb;` (+35–50% payload) to obtain node IDs and relation members safely. | Works on **existing production query** (`out tags center;`). Zero payload increase. |
| **Result Starvation Relief** | High: Consolidates repeated river ways into 1 slot. | High: Caps contiguous/similar features to $N_{cap}$ slots (e.g. max 2 per feature name/category). |
| **Computational Overhead** | Graph building, spatial grid hashing, DSU clustering. | Lightweight sorting/filtering pass ($O(N \log N)$). |
| **Reversibility** | Requires cluster unpacking for downstream details. | Fully inspectable; all candidates accessible via pagination or category filters. |

---

## 3. Grounded Overpass Query & Data Migration Strategy

If Solution A (Identity Resolution) is pursued, the Overpass query must specify:
```overpass
[out:json][timeout:25];
(
  // terrain category filters
);
out body center bb;
```

### Justification:
- `body` supplies `nodes: [id_start, ..., id_end]` and `members: [{ref, role, type}, ...]`.
- This enables **authoritative identity resolution**:
  1. Ways that share an exact node ID (`w1.nodes[-1] == w2.nodes[0]`).
  2. Ways that share a parent relation (`waterway=river` relation).
- Bounding box `bb` enables coarse distance pruning.
- Avoids `out geom;`, preserving bounded latency and staying well within the NATURE-FAST 30-second budget.

---

## 4. Adversarial Merge Predicate Rules

For any candidate pair $(A, B)$ generated via spatial cell indexing ($S = 500\text{m}$):

### 4.1 Positive Merge Evidence (Must satisfy at least ONE):
1. **Explicit Relation Match:** Both belong to the same OSM relation ID of category water/forest.
2. **Shared Endpoint Node ID:** Both are ways, share an endpoint node ID, and have matching non-generic names.
3. **Contiguous Unnamed Flow:** Both are unnamed ways, share an endpoint node ID, have matching `waterway` tag, and are within 50m.
4. **Adjacent Area Parcels:** Both are forest ways/relations, share non-generic name, and bounding boxes touch/overlap within 30m.

### 4.2 Absolute Vetoes (Never Merge):
1. **Generic Name Collisions:** Features sharing only generic names (*"Nullah"*, *"Canal"*, *"Choe"*, *"Drain"*) are NEVER merged by name alone.
2. **Conflicting Specific Names:** If both have non-generic names and names differ, NEVER merge (even if bounding boxes overlap), unless belonging to the exact same parent relation.
3. **Disjoint Waterbodies / Lakes:** Separate lakes or check dams separated by $\ge 50\text{m}$ of land are NEVER merged.
4. **Hill Peaks:** Distinct hill peaks/summits are NEVER merged.
5. **Cross-Feature Types:** Canal crossing a river without relation membership is NEVER merged.
6. **Parallel Overlapping Ways:** Parallel waterways without shared endpoint node IDs or shared relations are NEVER merged, regardless of bounding-box proximity.

---

## 5. Rollout Decision Framework

The system should remain on **Solution B (Presentation Diversity)** in production until:
1. `out body center bb;` payload and parsing overhead are benchmarked across diverse Overpass public mirrors.
2. Adversarial tests confirm 0 false merges across boundary-truncated, braided, and generic-named OSM topologies.
3. Feature flag `ENABLE_GEOMETRIC_IDENTITY_RESOLUTION = False` remains the production default.
