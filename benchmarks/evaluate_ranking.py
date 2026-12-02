"""Quantitative evaluation harness for Nature Explorer relevance ranking.

Compares:
1. Baseline: Pure Distance-Only Sorting (current production default).
2. Solution R1: Multi-Factor Transparent Relevance Ranking (`services/ranking.py`).

Measures:
- NDCG@5 and NDCG@10 (Normalized Discounted Cumulative Gain).
- MRR (Mean Reciprocal Rank of first premier destination).
- Precision@5 (relevance >= 3).
- Low-Amenity Intrusion Rate in Top 5 (relevance <= 1).
- Execution latency across candidate scales.
- Input-order permutation stability across 50 trials.
"""

from __future__ import annotations

import math
import random
import time
from typing import Any, Dict, List, Sequence, Tuple

from benchmarks.ranking_fixtures import (
    RankingCandidateFixture,
    build_ranking_benchmark_dataset,
)
from models.place import Place
from services.ranking import rank_places_by_relevance


def dcg_at_k(relevance_scores: Sequence[int], k: int) -> float:
    """Compute Discounted Cumulative Gain at rank k."""
    dcg = 0.0
    for i, rel in enumerate(relevance_scores[:k], start=1):
        dcg += (2.0**rel - 1.0) / math.log2(i + 1.0)
    return dcg


def ndcg_at_k(relevance_scores: Sequence[int], ideal_scores: Sequence[int], k: int) -> float:
    """Compute Normalized Discounted Cumulative Gain at rank k."""
    actual_dcg = dcg_at_k(relevance_scores, k)
    ideal_dcg = dcg_at_k(ideal_scores, k)
    if ideal_dcg <= 0.0:
        return 0.0
    return actual_dcg / ideal_dcg


def compute_mrr(relevance_scores: Sequence[int], premier_threshold: int = 4) -> float:
    """Compute Reciprocal Rank of first item with relevance >= premier_threshold."""
    for idx, rel in enumerate(relevance_scores, start=1):
        if rel >= premier_threshold:
            return 1.0 / idx
    return 0.0


def evaluate_ranking_algorithms() -> Dict[str, Any]:
    """Execute complete quantitative benchmark."""
    fixtures = build_ranking_benchmark_dataset()
    places = [f.place for f in fixtures]
    rel_map = {f.place.id: f.ground_truth_relevance for f in fixtures}
    ideal_sorted_rels = sorted(rel_map.values(), reverse=True)

    # -------------------------------------------------------------------------
    # 1. Baseline: Distance-Only Sorting
    # -------------------------------------------------------------------------
    baseline_places = sorted(
        places,
        key=lambda p: (
            p.distance_km if p.distance_km is not None else float("inf"),
            p.terrain_category,
            p.osm_type,
            p.osm_id,
        ),
    )
    baseline_rels = [rel_map[p.id] for p in baseline_places]
    b_ndcg5 = ndcg_at_k(baseline_rels, ideal_sorted_rels, k=5)
    b_ndcg10 = ndcg_at_k(baseline_rels, ideal_sorted_rels, k=10)
    b_mrr = compute_mrr(baseline_rels, premier_threshold=4)
    b_prec5 = sum(1 for r in baseline_rels[:5] if r >= 3) / 5.0
    b_intrusion5 = sum(1 for r in baseline_rels[:5] if r <= 1) / 5.0

    # -------------------------------------------------------------------------
    # 2. Candidate Solution R1: Multi-Factor Relevance Ranking
    # -------------------------------------------------------------------------
    r1_result = rank_places_by_relevance(places)
    r1_places = r1_result.ranked_places
    r1_rels = [rel_map[p.id] for p in r1_places]
    r1_ndcg5 = ndcg_at_k(r1_rels, ideal_sorted_rels, k=5)
    r1_ndcg10 = ndcg_at_k(r1_rels, ideal_sorted_rels, k=10)
    r1_mrr = compute_mrr(r1_rels, premier_threshold=4)
    r1_prec5 = sum(1 for r in r1_rels[:5] if r >= 3) / 5.0
    r1_intrusion5 = sum(1 for r in r1_rels[:5] if r <= 1) / 5.0

    # -------------------------------------------------------------------------
    # 3. Input-Order Permutation Stability Test
    # -------------------------------------------------------------------------
    r1_stable = True
    base_order = [p.id for p in r1_places]
    rng = random.Random(42)
    for _ in range(50):
        shuffled = list(places)
        rng.shuffle(shuffled)
        shuffled_res = rank_places_by_relevance(shuffled)
        if [p.id for p in shuffled_res.ranked_places] != base_order:
            r1_stable = False
            break

    # -------------------------------------------------------------------------
    # 4. Latency Scaling Benchmark
    # -------------------------------------------------------------------------
    latency_results: Dict[str, float] = {}
    for count in (50, 200, 1000):
        # Generate scale by replicating dataset
        scale_places = []
        for c in range(count):
            orig = places[c % len(places)]
            scale_places.append(
                Place(
                    id=f"{orig.osm_type}/{orig.osm_id + (c * 100000)}",
                    osm_type=orig.osm_type,
                    osm_id=orig.osm_id + (c * 100000),
                    name=orig.name,
                    display_name=orig.display_name,
                    terrain_category=orig.terrain_category,
                    latitude=orig.latitude,
                    longitude=orig.longitude,
                    tags=dict(orig.tags),
                    distance_km=orig.distance_km,
                    access_status=orig.access_status,
                )
            )

        t0 = time.perf_counter()
        _ = rank_places_by_relevance(scale_places)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latency_results[f"scale_{count}_ms"] = round(elapsed_ms, 2)

    return {
        "dataset_size": len(places),
        "premier_count": sum(1 for r in rel_map.values() if r == 4),
        "good_count": sum(1 for r in rel_map.values() if r == 3),
        "modest_count": sum(1 for r in rel_map.values() if r == 2),
        "low_count": sum(1 for r in rel_map.values() if r == 1),
        "inappropriate_count": sum(1 for r in rel_map.values() if r == 0),
        "baseline_distance_only": {
            "ndcg_at_5": round(b_ndcg5, 4),
            "ndcg_at_10": round(b_ndcg10, 4),
            "mrr": round(b_mrr, 4),
            "precision_at_5": round(b_prec5, 4),
            "intrusion_rate_at_5": round(b_intrusion5, 4),
            "top_5_ids": [p.id for p in baseline_places[:5]],
            "top_5_names": [p.display_name for p in baseline_places[:5]],
        },
        "solution_r1_multifactor": {
            "ndcg_at_5": round(r1_ndcg5, 4),
            "ndcg_at_10": round(r1_ndcg10, 4),
            "mrr": round(r1_mrr, 4),
            "precision_at_5": round(r1_prec5, 4),
            "intrusion_rate_at_5": round(r1_intrusion5, 4),
            "top_5_ids": [p.id for p in r1_places[:5]],
            "top_5_names": [p.display_name for p in r1_places[:5]],
            "order_stable_50_trials": r1_stable,
        },
        "latency_scaling": latency_results,
    }


if __name__ == "__main__":
    import json

    results = evaluate_ranking_algorithms()
    print(json.dumps(results, indent=2))
