"""Comprehensive adversarial evaluation harness for Nature Explorer identity resolution.

Compares:
1. Baseline (Current Production ID-based deduplication)
2. Candidate 1 (Centroid Proximity <= 350m)
3. Candidate 2 (Initial Bounding-Box + Grid prototype)
4. Candidate 3 / Solution A (Audited Adversarial Identity Resolution with node/relation evidence & generic-name vetoes)
5. Solution B (Presentation Diversity: Capped-affinity diverse re-ranking with zero false-merge risk)

Measures:
- Pairwise Precision, Recall, False Merges, Missed Merges
- Local False Merge Rate
- Cluster Purity and Completeness
- Top 10 and Top 20 Ground-Truth Cluster and Category Diversity
- Input Order Stability across permutations
- Scaling across N = 50, 250, 1000, 2500 elements
"""

from __future__ import annotations

import collections
import copy
import math
import random
import time
import tracemalloc
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from benchmarks.adversarial_fixtures import generate_adversarial_dataset
from models.place import Place
from nature_fast.engine import haversine_m
from services.deduplication import deduplicate_places
from services.normalizer import normalize_elements
from services.presentation_diversity import (
    apply_presentation_diversity as prod_apply_presentation_diversity,
)


GENERIC_TERMS = {
    "nullah", "choe", "khadd", "canal", "drain", "stream", "river", "waterway",
    "forest", "wood", "jungle", "reserved forest", "pond", "talai", "lake",
    "unnamed", "branch", "distributary",
}


def is_generic_name(name: Optional[str]) -> bool:
    if not name:
        return True
    cleaned = name.strip().lower()
    return cleaned in GENERIC_TERMS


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


# ---------------------------------------------------------------------------
# Candidate 1: Centroid Proximity
# ---------------------------------------------------------------------------
def candidate_1_clustering(places: Sequence[Place], max_dist_m: float = 350.0) -> Tuple[List[Place], UnionFind]:
    n = len(places)
    uf = UnionFind(n)
    if n <= 1:
        return list(places), uf
    for i in range(n):
        for j in range(i + 1, n):
            p1, p2 = places[i], places[j]
            if p1.terrain_category != p2.terrain_category:
                continue
            if p1.terrain_category in ("hills_peaks", "lakes"):
                continue
            name1 = p1.name.strip().lower() if p1.name else None
            name2 = p2.name.strip().lower() if p2.name else None
            if name1 != name2:
                continue
            dist = haversine_m(p1.latitude, p1.longitude, p2.latitude, p2.longitude)
            if dist <= max_dist_m:
                uf.union(i, j)
    return _build_clusters(uf, places), uf


# ---------------------------------------------------------------------------
# Candidate 2: Bounding Box Prototype (from evaluate_diversity.py)
# ---------------------------------------------------------------------------
def candidate_2_clustering(
    places: Sequence[Place],
    elements_by_id: Dict[str, Dict[str, Any]],
    max_linear_gap_m: float = 50.0,
    max_area_gap_m: float = 50.0,
) -> Tuple[List[Place], UnionFind]:
    n = len(places)
    uf = UnionFind(n)
    if n <= 1:
        return list(places), uf
    cell_deg = 0.005
    grid: Dict[Tuple[int, int], List[int]] = collections.defaultdict(list)
    for idx, p in enumerate(places):
        grid[(int(math.floor(p.latitude / cell_deg)), int(math.floor(p.longitude / cell_deg)))].append(idx)

    neighbor_offsets = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 0), (0, 1), (1, -1), (1, 0), (1, 1)]
    for (gx, gy), cell_indices in grid.items():
        neighbors: List[int] = []
        for ox, oy in neighbor_offsets:
            neighbors.extend(grid.get((gx + ox, gy + oy), []))
        for i in cell_indices:
            p_i = places[i]
            if p_i.terrain_category in ("hills_peaks", "lakes"):
                continue
            for j in neighbors:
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
                e_i = elements_by_id.get(p_i.id, {})
                e_j = elements_by_id.get(p_j.id, {})
                bounds_i = e_i.get("bounds")
                bounds_j = e_j.get("bounds")
                if bounds_i and bounds_j:
                    d_lat = max(0.0, max(bounds_i["minlat"] - bounds_j["maxlat"], bounds_j["minlat"] - bounds_i["maxlat"]))
                    d_lon = max(0.0, max(bounds_i["minlon"] - bounds_j["maxlon"], bounds_j["minlon"] - bounds_i["maxlon"]))
                    dist = haversine_m(p_i.latitude, p_i.longitude, p_i.latitude + d_lat, p_i.longitude + d_lon)
                else:
                    dist = haversine_m(p_i.latitude, p_i.longitude, p_j.latitude, p_j.longitude)
                max_gap = max_linear_gap_m if p_i.terrain_category == "rivers" else max_area_gap_m
                if not both_named:
                    max_gap = min(max_gap, 30.0)
                if dist <= max_gap:
                    uf.union(i, j)
    return _build_clusters(uf, places), uf


# ---------------------------------------------------------------------------
# Candidate 3 / Solution A: Audited Adversarial Identity Resolution
# ---------------------------------------------------------------------------
def candidate_3_clustering(
    places: Sequence[Place],
    elements_by_id: Dict[str, Dict[str, Any]],
    max_gap_m: float = 50.0,
) -> Tuple[List[Place], UnionFind]:
    n = len(places)
    uf = UnionFind(n)
    if n <= 1:
        return list(places), uf
    cell_deg = 0.005
    grid: Dict[Tuple[int, int], List[int]] = collections.defaultdict(list)
    for idx, p in enumerate(places):
        grid[(int(math.floor(p.latitude / cell_deg)), int(math.floor(p.longitude / cell_deg)))].append(idx)

    # Pre-extract topological properties from elements
    node_endpoints: Dict[str, Set[int]] = {}
    relation_memberships: Dict[str, Set[int]] = collections.defaultdict(set)

    for p in places:
        elem = elements_by_id.get(p.id, {})
        nodes = elem.get("nodes", [])
        if len(nodes) >= 2:
            node_endpoints[p.id] = {nodes[0], nodes[-1]}
        elif len(nodes) == 1:
            node_endpoints[p.id] = {nodes[0]}
        else:
            node_endpoints[p.id] = set()

    for p in places:
        elem = elements_by_id.get(p.id, {})
        if elem.get("type") == "relation":
            for m in elem.get("members", []):
                ref_key = f"{m.get('type')}/{m.get('ref')}"
                relation_memberships[ref_key].add(elem["id"])

    neighbor_offsets = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 0), (0, 1), (1, -1), (1, 0), (1, 1)]
    for (gx, gy), cell_indices in grid.items():
        neighbors: List[int] = []
        for ox, oy in neighbor_offsets:
            neighbors.extend(grid.get((gx + ox, gy + oy), []))
        for i in cell_indices:
            p_i = places[i]
            for j in neighbors:
                if j <= i:
                    continue
                p_j = places[j]

                # Hard Veto 1: Peaks are never merged with other peaks
                if p_i.terrain_category == "hills_peaks" and p_j.terrain_category == "hills_peaks":
                    continue
                # Hard Veto 2: Lakes are never merged across separate waterbodies
                if p_i.terrain_category == "lakes" and p_j.terrain_category == "lakes":
                    continue
                # Hard Veto 3: Category mismatch
                if p_i.terrain_category != p_j.terrain_category:
                    # Allow peak node + area locality for same summit
                    if {p_i.terrain_category, p_j.terrain_category} == {"hills_peaks", "other"}:
                        pass
                    else:
                        continue

                # Evidence Check 1: Shared Relation Membership (Authoritative)
                rels_i = relation_memberships.get(p_i.id, set())
                rels_j = relation_memberships.get(p_j.id, set())
                shared_rels = rels_i.intersection(rels_j)
                if shared_rels:
                    uf.union(i, j)
                    continue

                # If relation is paired with its member
                if p_i.osm_type == "relation" and p_j.osm_id in [m.get("ref") for m in elements_by_id.get(p_i.id, {}).get("members", [])]:
                    uf.union(i, j)
                    continue
                if p_j.osm_type == "relation" and p_i.osm_id in [m.get("ref") for m in elements_by_id.get(p_j.id, {}).get("members", [])]:
                    uf.union(i, j)
                    continue

                # Names
                name_i = p_i.name.strip().lower() if p_i.name else None
                name_j = p_j.name.strip().lower() if p_j.name else None

                # Hard Veto 4: Conflicting non-generic names
                if name_i and name_j and not is_generic_name(name_i) and not is_generic_name(name_j):
                    if name_i != name_j:
                        continue

                # Hard Veto 5: Generic name veto
                if is_generic_name(name_i) or is_generic_name(name_j):
                    # For generic names, require SHARED ENDPOINT NODE ID to prevent parallel/distant false merge
                    nodes_i = node_endpoints.get(p_i.id, set())
                    nodes_j = node_endpoints.get(p_j.id, set())
                    if not nodes_i or not nodes_j or not nodes_i.intersection(nodes_j):
                        continue

                # Evidence Check 2: Shared Endpoint Node ID (Topology)
                nodes_i = node_endpoints.get(p_i.id, set())
                nodes_j = node_endpoints.get(p_j.id, set())
                if nodes_i and nodes_j and nodes_i.intersection(nodes_j):
                    # They physically touch at a junction node
                    uf.union(i, j)
                    continue

                # Evidence Check 3: Short unmapped gap between identically named ways
                if name_i and name_j and name_i == name_j and not is_generic_name(name_i):
                    e_i = elements_by_id.get(p_i.id, {})
                    e_j = elements_by_id.get(p_j.id, {})
                    bounds_i = e_i.get("bounds")
                    bounds_j = e_j.get("bounds")
                    if bounds_i and bounds_j:
                        d_lat = max(0.0, max(bounds_i["minlat"] - bounds_j["maxlat"], bounds_j["minlat"] - bounds_i["maxlat"]))
                        d_lon = max(0.0, max(bounds_i["minlon"] - bounds_j["maxlon"], bounds_j["minlon"] - bounds_i["maxlon"]))
                        dist = haversine_m(p_i.latitude, p_i.longitude, p_i.latitude + d_lat, p_i.longitude + d_lon)
                    else:
                        dist = haversine_m(p_i.latitude, p_i.longitude, p_j.latitude, p_j.longitude)
                    if dist <= max_gap_m:
                        uf.union(i, j)

    return _build_clusters(uf, places), uf


# ---------------------------------------------------------------------------
# Solution B: Presentation Diversity (Capped-Affinity Re-ranking)
# ---------------------------------------------------------------------------
def solution_b_presentation_diversity(
    places: Sequence[Place],
    limit: int = 20,
    max_per_name: int = 1,
    max_per_generic: int = 2,
) -> List[Place]:
    """Preserves 100% individual OSM identity (zero false merges).

    Re-ranks results to prevent repeated contiguous segments of a single feature
    from crowding out diverse natural features in the top display slots.
    Delegates directly to services.presentation_diversity.apply_presentation_diversity.
    """
    res = prod_apply_presentation_diversity(
        places,
        limit=limit,
        max_per_name=max_per_name,
        max_per_local_group=max_per_generic,
    )
    return res.primary_places


def _build_clusters(uf: UnionFind, places: Sequence[Place]) -> List[Place]:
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
            warnings=list(rep.warnings) + [f"Clustered {len(member_places)} segments"],
        )
        consolidated.append(rep_copy)
    consolidated.sort(key=lambda p: (p.distance_km if p.distance_km is not None else float("inf"), p.osm_id))
    return consolidated


# ---------------------------------------------------------------------------
# Metric Evaluation Functions
# ---------------------------------------------------------------------------
def compute_pairwise_metrics(
    pred_places: Sequence[Place],
    original_places: Sequence[Place],
    ground_truth: Dict[str, str],
    uf_pred: Optional[UnionFind] = None,
) -> Dict[str, Any]:
    """Computes rigorous pairwise merge metrics with explicit denominators."""
    valid_ids = [p.id for p in original_places if p.id in ground_truth]
    n = len(valid_ids)
    if n <= 1:
        return {"precision": 1.0, "recall": 1.0, "false_merges": 0, "missed_merges": 0}

    # Map place id to predicted cluster id
    # If using consolidated places directly:
    pred_cluster_map: Dict[str, str] = {}
    for p in pred_places:
        # Check warnings for clustered members
        clustered_ids = [p.id]
        for w in p.warnings:
            if "Clustered" in w or "Consolidated" in w:
                pass
        pred_cluster_map[p.id] = p.id

    # More accurately: build partitions
    tp = 0
    fp = 0
    fn = 0
    tn = 0

    # Group original places into predicted clusters
    # Build mapping from original place ID to rep ID
    orig_to_rep: Dict[str, str] = {}
    if uf_pred:
        id_to_idx = {p.id: i for i, p in enumerate(original_places)}
        for p in original_places:
            root = uf_pred.find(id_to_idx[p.id])
            orig_to_rep[p.id] = original_places[root].id
    else:
        for p in original_places:
            orig_to_rep[p.id] = p.id

    for i in range(n):
        id_i = valid_ids[i]
        gt_i = ground_truth[id_i]
        rep_i = orig_to_rep.get(id_i, id_i)
        for j in range(i + 1, n):
            id_j = valid_ids[j]
            gt_j = ground_truth[id_j]
            rep_j = orig_to_rep.get(id_j, id_j)

            pred_same = (rep_i == rep_j)
            gt_same = (gt_i == gt_j)

            if pred_same and gt_same:
                tp += 1
            elif pred_same and not gt_same:
                fp += 1
            elif not pred_same and gt_same:
                fn += 1
            else:
                tn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    local_false_merge_rate = fp / (tp + fp) if (tp + fp) > 0 else 0.0

    # Cluster Purity and Completeness
    clusters: Dict[str, List[str]] = collections.defaultdict(list)
    gt_classes: Dict[str, List[str]] = collections.defaultdict(list)
    for p_id in valid_ids:
        rep = orig_to_rep.get(p_id, p_id)
        clusters[rep].append(p_id)
        gt_classes[ground_truth[p_id]].append(p_id)

    purity_sum = 0
    for member_ids in clusters.values():
        counts = collections.Counter(ground_truth[m] for m in member_ids)
        purity_sum += max(counts.values())
    purity = purity_sum / n

    comp_sum = 0
    for member_ids in gt_classes.values():
        counts = collections.Counter(orig_to_rep.get(m, m) for m in member_ids)
        comp_sum += max(counts.values())
    completeness = comp_sum / n

    return {
        "total_evaluated_elements": n,
        "total_pairs_evaluated": n * (n - 1) // 2,
        "true_positives": tp,
        "false_positives_false_merges": fp,
        "false_negatives_missed_merges": fn,
        "true_negatives": tn,
        "pairwise_precision": round(precision, 4),
        "pairwise_recall": round(recall, 4),
        "local_false_merge_rate": round(local_false_merge_rate, 4),
        "cluster_purity": round(purity, 4),
        "cluster_completeness": round(completeness, 4),
    }


def evaluate_top_k(
    places: Sequence[Place],
    ground_truth: Dict[str, str],
    k: int = 10,
) -> Dict[str, Any]:
    top_k = places[:k]
    gt_clusters: Set[str] = set()
    categories: Set[str] = set()
    ghaggar_count = 0
    for p in top_k:
        if p.id in ground_truth:
            gt_clusters.add(ground_truth[p.id])
            if "ghaggar" in ground_truth[p.id]:
                ghaggar_count += 1
        if p.terrain_category:
            categories.add(p.terrain_category)
    return {
        "k": k,
        "displayed_count": len(top_k),
        "distinct_physical_entities": len(gt_clusters),
        "distinct_terrain_categories": len(categories),
        "ghaggar_slots_consumed": ghaggar_count,
    }


def run_adversarial_suite() -> Dict[str, Any]:
    raw_elements, ground_truth = generate_adversarial_dataset()
    elements_by_id = {f"{e.get('type')}/{e.get('id')}": e for e in raw_elements if 'type' in e and 'id' in e}

    places, warnings = normalize_elements(raw_elements)
    origin_lat, origin_lon = 30.7333, 76.7794
    for p in places:
        dist_m = haversine_m(origin_lat, origin_lon, p.latitude, p.longitude)
        p.distance_km = round(dist_m / 1000.0, 3)

    results: Dict[str, Any] = {
        "fixture_summary": {
            "raw_element_count": len(raw_elements),
            "normalized_valid_place_count": len(places),
            "unique_ground_truth_clusters": len(set(ground_truth.values())),
        }
    }

    # 1. Baseline
    cur_places, _ = deduplicate_places(places)
    cur_places.sort(key=lambda p: (p.distance_km if p.distance_km is not None else float("inf"), p.osm_id))
    results["baseline_current_production"] = {
        "metrics": compute_pairwise_metrics(cur_places, places, ground_truth, uf_pred=None),
        "top_10": evaluate_top_k(cur_places, ground_truth, 10),
        "top_20": evaluate_top_k(cur_places, ground_truth, 20),
    }

    # 2. Candidate 1 (Centroid-only)
    c1_places, c1_uf = candidate_1_clustering(places)
    results["candidate_1_centroid_only"] = {
        "metrics": compute_pairwise_metrics(c1_places, places, ground_truth, uf_pred=c1_uf),
        "top_10": evaluate_top_k(c1_places, ground_truth, 10),
        "top_20": evaluate_top_k(c1_places, ground_truth, 20),
    }

    # 3. Candidate 2 (Bbox prototype from earlier)
    c2_places, c2_uf = candidate_2_clustering(places, elements_by_id)
    results["candidate_2_bbox_prototype"] = {
        "metrics": compute_pairwise_metrics(c2_places, places, ground_truth, uf_pred=c2_uf),
        "top_10": evaluate_top_k(c2_places, ground_truth, 10),
        "top_20": evaluate_top_k(c2_places, ground_truth, 20),
    }

    # 4. Candidate 3 / Solution A (Audited Adversarial Clustering)
    c3_places, c3_uf = candidate_3_clustering(places, elements_by_id)
    results["candidate_3_solution_a_audited_clustering"] = {
        "metrics": compute_pairwise_metrics(c3_places, places, ground_truth, uf_pred=c3_uf),
        "top_10": evaluate_top_k(c3_places, ground_truth, 10),
        "top_20": evaluate_top_k(c3_places, ground_truth, 20),
    }

    # 5. Solution B: Presentation Diversity
    sol_b_places = solution_b_presentation_diversity(places, limit=50)
    results["solution_b_presentation_diversity"] = {
        "metrics": compute_pairwise_metrics(sol_b_places, places, ground_truth, uf_pred=None),
        "top_10": evaluate_top_k(sol_b_places, ground_truth, 10),
        "top_20": evaluate_top_k(sol_b_places, ground_truth, 20),
    }

    # Order Permutation Stability Check (Testing 10 random shuffles for Solution A and Solution B)
    rng = random.Random(42)
    c3_stable = True
    sol_b_stable = True
    ref_c3 = [p.id for p in c3_places]
    ref_b = [p.id for p in sol_b_places[:20]]

    for _ in range(10):
        shuffled = list(places)
        rng.shuffle(shuffled)
        c3_shuffled, _ = candidate_3_clustering(shuffled, elements_by_id)
        if [p.id for p in c3_shuffled] != ref_c3:
            c3_stable = False
        sol_b_shuffled = solution_b_presentation_diversity(shuffled, limit=20)
        if [p.id for p in sol_b_shuffled] != ref_b:
            sol_b_stable = False

    results["order_permutation_stability"] = {
        "permutations_tested": 10,
        "solution_a_c3_order_stable": c3_stable,
        "solution_b_order_stable": sol_b_stable,
    }

    # Scaling Benchmark (N = 50, 250, 1000, 2500)
    scaling_results = []
    for target_n in [50, 250, 1000, 2500]:
        synth_places: List[Place] = []
        synth_elems: Dict[str, Dict[str, Any]] = {}
        for idx in range(target_n):
            lat = 30.70 + (idx % 50) * 0.005 + (idx // 50) * 0.0001
            lon = 76.70 + (idx % 50) * 0.005
            p_id = f"way/{50000 + idx}"
            cat = ["rivers", "forests", "lakes", "hills_peaks"][idx % 4]
            name = f"Feature {idx // 5}" if idx % 3 != 0 else None
            p = Place(
                id=p_id, osm_type="way", osm_id=50000 + idx, name=name,
                display_name=name or f"Unnamed {cat}",
                terrain_category=cat, latitude=lat, longitude=lon, distance_km=round(idx * 0.01, 2)
            )
            synth_places.append(p)
            synth_elems[p_id] = {
                "type": "way", "id": 50000 + idx,
                "center": {"lat": lat, "lon": lon},
                "bounds": {"minlat": lat, "minlon": lon, "maxlat": lat + 0.002, "maxlon": lon + 0.002},
                "nodes": [100000 + idx, 100000 + idx + 1],
            }

        tracemalloc.start()
        t0 = time.perf_counter()
        _, _ = candidate_3_clustering(synth_places, synth_elems)
        t_c3 = (time.perf_counter() - t0) * 1000.0
        c3_peak_mem = tracemalloc.get_traced_memory()[1] / 1024.0
        tracemalloc.stop()

        tracemalloc.start()
        t0 = time.perf_counter()
        _ = solution_b_presentation_diversity(synth_places, limit=20)
        t_sol_b = (time.perf_counter() - t0) * 1000.0
        b_peak_mem = tracemalloc.get_traced_memory()[1] / 1024.0
        tracemalloc.stop()

        scaling_results.append({
            "elements_n": target_n,
            "solution_a_runtime_ms": round(t_c3, 3),
            "solution_a_peak_kb": round(c3_peak_mem, 1),
            "solution_b_runtime_ms": round(t_sol_b, 3),
            "solution_b_peak_kb": round(b_peak_mem, 1),
        })

    results["scaling_benchmark"] = scaling_results
    return results


if __name__ == "__main__":
    import json
    res = run_adversarial_suite()
    print(json.dumps(res, indent=2))
