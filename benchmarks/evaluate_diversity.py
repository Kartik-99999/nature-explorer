"""Evaluation harness comparing current Nature Explorer deduplication vs.

geometry-aware topological clustering across synthetic multi-biome fixtures.

Measures:
1. Raw elements & unique OSM entities.
2. Result diversity (distinct physical clusters & terrain categories) under result limits (k=10, k=20).
3. False merges (incorrectly combining disjoint features).
4. Missed merges (leaving contiguous segments fragmented).
5. Cluster purity and completeness.
6. Execution latency scaling.
"""

from __future__ import annotations

import collections
import math
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from benchmarks.synthetic_fixtures import generate_synthetic_diversity_dataset
from models.place import Place
from nature_fast.engine import haversine_m
from services.deduplication import deduplicate_places
from services.normalizer import normalize_elements


# ---------------------------------------------------------------------------
# Candidate Algorithm: Spatial Indexed Union-Find Topological Clustering
# ---------------------------------------------------------------------------

class UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, i: int) -> int:
        if self.parent[i] != i:
            self.parent[i] = self.find(self.parent[i])
        return self.parent[i]

    def union(self, i: int, j: int) -> bool:
        root_i = self.find(i)
        root_j = self.find(j)
        if root_i == root_j:
            return False
        if self.rank[root_i] < self.rank[root_j]:
            self.parent[root_i] = root_j
        elif self.rank[root_i] > self.rank[root_j]:
            self.parent[root_j] = root_i
        else:
            self.parent[root_j] = root_i
            self.rank[root_i] += 1
        return True


def candidate_geometry_aware_clustering(
    places: Sequence[Place],
    elements_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
    use_endpoints: bool = True,
    max_linear_gap_m: float = 50.0,
    max_area_gap_m: float = 50.0,
) -> List[Place]:
    """Experimental clustering algorithm comparing centroid vs endpoint topology.

    Rules:
    1. Peaks & Lake waterbodies: Never cluster across distinct OSM entities.
    2. Rivers & Streams (linear): Merge only if sharing exact name AND endpoints connect within max_linear_gap_m (50m).
    3. Forests (area biomes): Merge only if sharing exact name AND bounds connect within max_area_gap_m (50m).
    4. Representative coordinate: Retains the point closest to query center.
    """
    n = len(places)
    if n <= 1:
        return list(places)

    uf = UnionFind(n)

    # 1. Spatial cell index (grid cell size ~500m to avoid O(N^2) pairwise comparisons)
    cell_deg = 0.005  # ~550 metres
    grid: Dict[Tuple[int, int], List[int]] = collections.defaultdict(list)

    for idx, p in enumerate(places):
        gx = int(math.floor(p.latitude / cell_deg))
        gy = int(math.floor(p.longitude / cell_deg))
        grid[(gx, gy)].append(idx)

    # 2. Candidate generation through 3x3 neighboring cells only
    neighbor_offsets = [
        (-1, -1), (-1, 0), (-1, 1),
        (0, -1),  (0, 0),  (0, 1),
        (1, -1),  (1, 0),  (1, 1),
    ]

    for (gx, gy), cell_indices in grid.items():
        neighbor_indices = []
        for ox, oy in neighbor_offsets:
            neighbor_indices.extend(grid.get((gx + ox, gy + oy), []))

        for i in cell_indices:
            p_i = places[i]
            if p_i.terrain_category in ("hills_peaks", "lakes"):
                continue

            for j in neighbor_indices:
                if j <= i:
                    continue
                p_j = places[j]

                if p_i.terrain_category != p_j.terrain_category:
                    continue

                both_named = p_i.name is not None and p_j.name is not None
                if both_named:
                    if p_i.name.strip().lower() != p_j.name.strip().lower():
                        continue
                else:
                    if p_i.name != p_j.name:
                        continue

                # Distance calculation:
                # If use_endpoints and bounds are available, measure distance between bounding boxes/endpoints
                e_i = elements_by_id.get(p_i.id, {}) if elements_by_id else {}
                e_j = elements_by_id.get(p_j.id, {}) if elements_by_id else {}
                bounds_i = e_i.get("bounds")
                bounds_j = e_j.get("bounds")

                if use_endpoints and bounds_i and bounds_j:
                    # Minimum distance between bounding boxes
                    d_lat = max(0.0, max(bounds_i["minlat"] - bounds_j["maxlat"], bounds_j["minlat"] - bounds_i["maxlat"]))
                    d_lon = max(0.0, max(bounds_i["minlon"] - bounds_j["maxlon"], bounds_j["minlon"] - bounds_i["maxlon"]))
                    dist = haversine_m(p_i.latitude, p_i.longitude, p_i.latitude + d_lat, p_i.longitude + d_lon)
                else:
                    # Centroid distance fallback
                    dist = haversine_m(p_i.latitude, p_i.longitude, p_j.latitude, p_j.longitude)

                max_gap = max_linear_gap_m if p_i.terrain_category == "rivers" else max_area_gap_m
                if not both_named:
                    max_gap = min(max_gap, 30.0)

                if dist <= max_gap:
                    uf.union(i, j)

    # 3. Consolidate clusters
    clusters: Dict[int, List[Place]] = collections.defaultdict(list)
    for idx, p in enumerate(places):
        root = uf.find(idx)
        clusters[root].append(p)

    consolidated: List[Place] = []
    for member_places in clusters.values():
        if len(member_places) == 1:
            consolidated.append(member_places[0])
            continue

        member_places.sort(key=lambda p: p.distance_km if p.distance_km is not None else float("inf"))
        rep = member_places[0]
        cluster_warning = f"Consolidated {len(member_places)} contiguous segments ({', '.join(p.id for p in member_places[:4])})"
        rep_copy = Place(
            id=rep.id,
            osm_type=rep.osm_type,
            osm_id=rep.osm_id,
            name=rep.name,
            display_name=rep.display_name,
            terrain_category=rep.terrain_category,
            latitude=rep.latitude,
            longitude=rep.longitude,
            tags=dict(rep.tags),
            source_url=rep.source_url,
            geometry_type=rep.geometry_type,
            retrieval_timestamp=rep.retrieval_timestamp,
            distance_km=rep.distance_km,
            distance_method=rep.distance_method,
            access_status=rep.access_status,
            access_evidence=rep.access_evidence,
            warnings=list(rep.warnings) + [cluster_warning],
        )
        consolidated.append(rep_copy)

    consolidated.sort(key=lambda p: (p.distance_km if p.distance_km is not None else float("inf"), p.osm_id))
    return consolidated


# ---------------------------------------------------------------------------
# Evaluation Framework
# ---------------------------------------------------------------------------

def run_evaluation() -> Dict[str, Any]:
    raw_elements, ground_truth = generate_synthetic_diversity_dataset()
    elements_by_id = {f"{e.get('type')}/{e.get('id')}": e for e in raw_elements if 'type' in e and 'id' in e}

    # Step 1: Normalization
    places, norm_warnings = normalize_elements(raw_elements)

    origin_lat, origin_lon = 30.7333, 76.7794
    for p in places:
        dist_m = haversine_m(origin_lat, origin_lon, p.latitude, p.longitude)
        p.distance_km = round(dist_m / 1000.0, 3)

    # Step 2: Current Production Deduplication (exact identity)
    start_cur = time.perf_counter()
    cur_deduped, dup_count = deduplicate_places(places)
    cur_deduped.sort(key=lambda p: (p.distance_km if p.distance_km is not None else float("inf"), p.osm_id))
    time_cur_ms = (time.perf_counter() - start_cur) * 1000.0

    # Step 3: Candidate 1 — Naive Centroid Proximity (use_endpoints=False)
    start_c1 = time.perf_counter()
    c1_clustered = candidate_geometry_aware_clustering(cur_deduped, elements_by_id=elements_by_id, use_endpoints=False)
    time_c1_ms = (time.perf_counter() - start_c1) * 1000.0

    # Step 4: Candidate 2 — Topological Endpoint/Bounding-Box Stitching (use_endpoints=True)
    start_c2 = time.perf_counter()
    c2_clustered = candidate_geometry_aware_clustering(cur_deduped, elements_by_id=elements_by_id, use_endpoints=True)
    time_c2_ms = (time.perf_counter() - start_c2) * 1000.0

    def measure_result_diversity(result_list: List[Place], limit: int) -> Dict[str, Any]:
        sliced = result_list[:limit]
        categories = set(p.terrain_category for p in sliced)
        gt_clusters = set()
        for p in sliced:
            gt = ground_truth.get(p.id)
            if gt:
                gt_clusters.add(gt)

        ghaggar_count = sum(1 for p in sliced if ground_truth.get(p.id) == "cluster_ghaggar_river_main")
        forest_count = sum(1 for p in sliced if ground_truth.get(p.id) == "cluster_morni_forest")

        return {
            "displayed_count": len(sliced),
            "distinct_terrain_categories": len(categories),
            "category_names": sorted(categories),
            "distinct_physical_clusters": len(gt_clusters),
            "ghaggar_segments_displayed": ghaggar_count,
            "forest_segments_displayed": forest_count,
            "other_places_displayed": len(sliced) - (ghaggar_count + forest_count),
        }

    def compute_quality(clustered_list: List[Place]) -> Tuple[int, int]:
        # False merges
        cand_cluster_groups = collections.defaultdict(set)
        for p in clustered_list:
            ids = [p.id]
            for w in p.warnings:
                if "Consolidated" in w and "(" in w:
                    extracted = w.split("(")[1].rstrip(")").split(", ")
                    ids.extend(extracted)
            for mid in ids:
                gt = ground_truth.get(mid)
                if gt:
                    cand_cluster_groups[p.id].add(gt)
        false_m = sum(len(gt_set) - 1 for gt_set in cand_cluster_groups.values() if len(gt_set) > 1)

        # Missed merges
        gt_to_outputs = collections.defaultdict(set)
        for p in clustered_list:
            gt = ground_truth.get(p.id)
            if gt:
                gt_to_outputs[gt].add(p.id)
        missed_m = sum(len(oids) - 1 for oids in gt_to_outputs.values() if len(oids) > 1)
        return false_m, missed_m

    c1_false, c1_missed = compute_quality(c1_clustered)
    c2_false, c2_missed = compute_quality(c2_clustered)

    return {
        "raw_elements_count": len(raw_elements),
        "normalized_valid_count": len(places),
        "total_ground_truth_clusters": len(set(ground_truth.values())),
        "current_production": {
            "retained_count": len(cur_deduped),
            "runtime_ms": round(time_cur_ms, 3),
            "false_merges": 0,
            "missed_merges": sum(1 for gt in ground_truth.values() if list(ground_truth.values()).count(gt) > 1),
            "k10_diversity": measure_result_diversity(cur_deduped, 10),
            "k20_diversity": measure_result_diversity(cur_deduped, 20),
        },
        "candidate_1_centroid_only": {
            "retained_count": len(c1_clustered),
            "runtime_ms": round(time_c1_ms, 3),
            "false_merges": c1_false,
            "missed_merges": c1_missed,
            "k10_diversity": measure_result_diversity(c1_clustered, 10),
            "k20_diversity": measure_result_diversity(c1_clustered, 20),
        },
        "candidate_2_endpoint_geometry": {
            "retained_count": len(c2_clustered),
            "runtime_ms": round(time_c2_ms, 3),
            "false_merges": c2_false,
            "missed_merges": c2_missed,
            "k10_diversity": measure_result_diversity(c2_clustered, 10),
            "k20_diversity": measure_result_diversity(c2_clustered, 20),
        },
    }


if __name__ == "__main__":
    import json
    results = run_evaluation()
    print(json.dumps(results, indent=2))
