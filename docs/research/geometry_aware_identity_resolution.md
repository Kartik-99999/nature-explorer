# Algorithm Research Specification: Geometry-Aware Topological Identity Resolution and Segment Clustering for OpenStreetMap Linear & Area Features

**Target Research System:** Gemini Chat / Argon 4  
**Project:** Nature Explorer — Geospatial Discovery Engine  
**Author:** Nature Explorer Reliability, QA & Spatial Algorithm Engineering  
**Date:** 2026-10-25 (Updated with Adversarial Audit Corrections)  
**Status:** SPECIFICATION AUDITED & CORRECTED  

---

## 1. Problem Statement

In OpenStreetMap (OSM), natural linear features (such as rivers, streams, and canals) and continuous area biomes (such as reserved forests and regional woodlands) are frequently partitioned by OSM contributors into multiple distinct `way` elements. For example, a single continuous watercourse (e.g. *Ghaggar River*) is partitioned into dozens of sequential way segments at administrative boundaries, bridges, and culverts, each with a unique numeric `osm_id`.

When a user searches within a 10–25 km radius, the current discovery engine returns up to 50 results. When multiple way segments of the same physical river or forest each occupy a separate result slot:
1. **Result Crowding / Monopolization:** A single river can consume 20–30 of the 50 result slots, starving users of other diverse biomes (e.g., lakes, hills, waterfalls).
2. **Representative Point Distortion:** Each segment centroid represents only that local piece rather than the overall feature, causing confusing map marker redundancy.

Conversely, a naive merge produces severe **false merges**:
- Unrelated streams in different valleys sharing common or vernacular names (e.g., *"Nullah"*, *"Khadd"*, *"Canal"*, or unnamed waterways) are incorrectly combined across tens of kilometres.
- Parallel waterways running close to each other with overlapping bounding boxes are erroneously merged.
- Distinct lakes or hill peaks in proximity are conflated.

---

## 2. Overpass API Output Modes & Grounded Data Constraints

An identity-resolution algorithm must not assume or invent data that the selected Overpass output mode cannot provide.

| Overpass Mode | Tags | Bounding Box (`bounds`) | Node IDs (`nodes`) | Node Lat/Lon Coordinates | Relation Members | Payload Overhead | Capabilities & Limitations |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `out tags center;` *(Current)* | Yes | No | No | No (Center only) | No | Baseline (1.0x) | Centroid only. Cannot compute endpoints, bounding boxes, or topology. |
| `out tags center bb;` *(Proposed in v1)* | Yes | Yes | No | No (Center only) | No | +12–16% | Bounding box available. **Cannot** compute endpoint vectors, node sharing, or true point-in-polygon. |
| `out body center bb;` | Yes | Yes | Yes (`nodes: [id, ...]`) | No (IDs only, no coords) | Yes (`members: [...]`) | +35–50% | Can detect **shared endpoint node IDs** and **relation membership**. **Cannot** calculate tangent vectors $\cos(\theta)$ without node coordinates. |
| `out geom;` *(Heavy)* | Yes | Yes | Yes | Yes (Full node chain) | Yes | +500–1200% | Full geometry. High bandwidth and JSON parsing cost; risks violating 30s deadline. |

### Critical Specification Corrections:
1. **Vector Alignment ($\cos(\theta)$) Struck Down:** Candidate B's directional cosine constraint requires full coordinate sequences (`out geom;`). It is **incompatible** with `out tags center bb;` and `out body center bb;` because node coordinates are not delivered.
2. **Shared Endpoint Node IDs Require `out body`:** Two ways can only be confirmed to touch at a common junction via `way1.nodes[-1] == way2.nodes[0]` if `out body` is queried.
3. **Bounding-Box Overlap $\neq$ Geometric Connectivity:** Parallel streams separated by 50m have overlapping bounding boxes if they meander. Bounding-box distance is $\le 0\text{m}$ for overlapping boxes, creating false merges if used as a sole proximity indicator.
4. **Point-in-Polygon Cannot Be Derived from Center + Bbox:** A node inside the bounding box of a concave or L-shaped polygon may lie on dry land outside the actual polygon. True point-in-polygon requires full polygon vertices (`out geom;`).
5. **Junction Degree Cannot Be Trusted:** In a spatially bounded query (e.g. `around:15000`), ways that continue outside the boundary are omitted. A node that is a 3-way river fork in reality will appear as degree 2 or degree 1 in the truncated result set.

---

## 3. Input and Output Contract

### Input Contract
A sequence of normalized feature candidates $F = \{f_1, f_2, \dots, f_n\}$, where each feature $f_i$ provides:
- `osm_type`: `str` (`"node"`, `"way"`, `"relation"`)
- `osm_id`: `int`
- `terrain_category`: `str` (e.g. `"rivers"`, `"forests"`)
- `name`: `Optional[str]`
- `normalized_name`: `Optional[str]` (with generic-name detection applied)
- `representative_coords`: $(lat_i, lon_i) \in [-90, 90] \times [-180, 180]$
- `bounding_box`: `Optional[Dict[str, float]]` (`minlat`, `minlon`, `maxlat`, `maxlon`)
- `node_endpoints`: `Optional[Tuple[int, int]]` (start and end node IDs when `out body` is used)
- `relation_ids`: `Optional[Set[int]]` (parent relations if member of waterway/multipolygon)
- `distance_m`: `float` from search center $(lat_0, lon_0)$

### Output Contract
A clustered sequence of consolidated features $C = \{c_1, c_2, \dots, c_m\}$ where $m \le n$:
- Each cluster $c_k$ represents a verified physical feature.
- `member_ids`: `tuple[str, ...]` (e.g. `("way/101", "way/102", "way/103")`)
- `display_name`: Canonical extracted name.
- `representative_coords`: The coordinate of the member segment **closest to the user query origin**.
- `distance_m`: $\min_{f \in c_k} (f.\text{distance\_m})$.
- `segment_count`: `int`
- Zero false merges between disjoint features separated by $> \delta_{\text{threshold}}$.

---

## 4. Name Normalization & Generic-Name Rules

OSM features often use generic or vernacular terms as names:
- Linear waterways: *"Nullah"*, *"Choe"*, *"Khadd"*, *"Canal"*, *"Drain"*, *"Branch"*, *"Stream"*, *"River"*, *"Waterway"*.
- Area biomes: *"Forest"*, *"Reserved Forest"*, *"Jungle"*, *"Bir"*, *"Van"*, *"Wood"*.

### Generic-Name Rule:
1. If `name` after stripping punctuation and lowercase matching consists **solely** of generic terms (or terms like *"unnamed"*, *"stream"*, *"drain"*), `normalized_name` is set to `None` for identity resolution purposes.
2. Two features sharing only a generic name (e.g. two separate waterways both called *"Nullah"*) must **never** be merged based on name equality. They must be treated under the strict unnamed topology rule (requiring shared endpoint node IDs or explicit relation membership).

---

## 5. Mathematical Formulation & Transitivity Controls

### 5.1 The Transitivity / Chaining Hazard
In connected-component clustering (Disjoint-Set Union-Find), if $A \sim B$ and $B \sim C$, then $A \sim C$.
Without strict constraints, transitivity causes:
- **River Chaining:** A main river merges with a canal, which merges with a parallel stream, merging an entire regional drainage basin into one monstrous cluster.
- **Forest Chaining:** Dozens of distinct local woodlands connected by narrow roadside hedgerows merge into an enormous county-spanning forest.

### 5.2 Transitivity Guardrails:
To prevent chaining, an edge $(u, v)$ is admitted into the graph if and only if all veto conditions pass:
1. **Category Equality:** $u.\text{terrain\_category} == v.\text{terrain\_category}$.
2. **Authoritative Evidence (One of the following must hold):**
   - **Rule 1 (Relation Membership):** Both features belong to the same parent relation ID ($u.\text{relation\_ids} \cap v.\text{relation\_ids} \neq \emptyset$).
   - **Rule 2 (Shared Endpoint Node ID):** Both features are linear ways and share an endpoint node ID ($u.\text{node\_endpoints} \cap v.\text{node\_endpoints} \neq \emptyset$) AND share an identical non-generic `normalized_name`.
   - **Rule 3 (Bounded Bbox Gap with Non-Generic Name):** Both features share an identical non-generic `normalized_name`, bounding-box distance $\le \tau_{gap}$ ($\le 50\text{m}$), AND maximum component diameter does not exceed $D_{\max} = 15\text{ km}$.
3. **Hard Vetoes (Never Merge):**
   - **Conflicting Specific Names:** If both features have non-generic names and $u.\text{normalized\_name} \neq v.\text{normalized\_name}$, they are NEVER merged (even if bounding boxes touch), UNLESS they share an explicit parent relation of type `waterway` / `multipolygon`.
   - **Hills / Peaks:** Distinct hill peaks (`terrain_category == "hills_peaks"`) are NEVER merged with other peaks under any threshold.
   - **Distinct Waterbodies / Lakes:** Lakes separated by $\ge 50\text{m}$ of land are NEVER merged.
   - **Canal Crossing River:** A canal (`waterway=canal`) crossing a natural river (`waterway=river`) must not merge unless they share the same name and network relation.

---

## 6. Algorithmic Complexity

Let $N = |F|$ be the number of candidate places in the search radius.
Let $B$ be the maximum feature density per spatial hash grid cell ($S = 500\text{m}$).

- **Spatial Hash Insertion:** $O(N)$ hash-table insertions.
- **Candidate Pair Evaluation:** For each cell, we check the $3 \times 3$ neighborhood. The number of candidate pairs is bounded by $O(N \cdot B)$. In sparse/normal geospatial regions, $B \le 10$, yielding $O(N)$ candidate checks. In extreme urban/dense clusters, $B \le N$, giving worst-case $O(N^2)$.
- **Veto and Distance Checks:** $O(1)$ per candidate pair (string comparison + bounding box arithmetic).
- **Union-Find:** $O(N \cdot \alpha(N))$ operations.
- **Overall Time Complexity:**
  - Typical Case: $O(N \cdot \alpha(N))$, executing in $< 1.0\text{ ms}$ for $N \le 500$.
  - Worst Case (All features in a single cell with generic names): $O(N^2)$.
- **Space Complexity:** $O(N)$ for spatial grid, DSU structures, and provenance records.
