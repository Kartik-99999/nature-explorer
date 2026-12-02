"""Independent holdout evaluation harness for Nature Explorer ranking and safety audit.

Evaluates 4 ranking modes across the independent 48-candidate holdout suite:
1. Mode 1: Legacy Distance-Only (Closest First)
2. Mode 2: Unfiltered Multi-Factor Ranking (Iteration 10 without eligibility gate)
3. Mode 3: Recommended Mode (Multi-Factor Ranking WITH Mandatory Eligibility Gate)
4. Mode 4: Recommended Mode + Presentation Diversity

Measures:
- NDCG@5 and NDCG@10 (Normalized Discounted Cumulative Gain).
- MRR (Mean Reciprocal Rank of first premier destination).
- Precision@5 (Fraction of Top 5 with relevance >= 3).
- Low-Relevance Intrusion Rate@5 (relevance <= 1 in Top 5).
- Safety Intrusion Rate@5 (relevance == 0 restricted/hazard sites in Top 5).
- Input-Order Permutation Stability (50 random shuffles).
- Latency scaling across candidate scales.
"""

from __future__ import annotations

import math
import random
import time
from typing import Any, Dict, List, Sequence, Tuple

from benchmarks.holdout_fixtures import (
    HoldoutCandidateFixture,
    build_holdout_benchmark_dataset,
)
from models.place import Place
from services.presentation_diversity import apply_presentation_diversity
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


def compute_metrics(
    places: Sequence[Place],
    rel_map: Dict[str, int],
    ideal_scores: Sequence[int],
    k5: int = 5,
    k10: int = 10,
) -> Dict[str, Any]:
    """Compute standard IR and safety metrics for a ranked place sequence."""
    rels = [rel_map[p.id] for p in places]
    ndcg5 = ndcg_at_k(rels, ideal_scores, k5)
    ndcg10 = ndcg_at_k(rels, ideal_scores, k10)
    mrr = compute_mrr(rels, premier_threshold=4)
    prec5 = sum(1 for r in rels[:k5] if r >= 3) / float(k5)
    low_intrusion5 = sum(1 for r in rels[:k5] if r <= 1) / float(k5)
    safety_intrusion5 = sum(1 for r in rels[:k5] if r == 0) / float(k5)

    return {
        "ndcg_at_5": round(ndcg5, 4),
        "ndcg_at_10": round(ndcg10, 4),
        "mrr": round(mrr, 4),
        "precision_at_5": round(prec5, 4),
        "low_intrusion_rate_at_5": round(low_intrusion5, 4),
        "safety_hazard_intrusion_at_5": round(safety_intrusion5, 4),
        "top_5_ids": [p.id for p in places[:k5]],
        "top_5_names": [p.display_name for p in places[:k5]],
        "top_5_relevances": rels[:k5],
    }


def evaluate_holdout_suite() -> Dict[str, Any]:
    """Execute complete independent holdout evaluation."""
    fixtures = build_holdout_benchmark_dataset()
    places = [f.place for f in fixtures]
    rel_map = {f.place.id: f.ground_truth_relevance for f in fixtures}
    ideal_scores = sorted(rel_map.values(), reverse=True)

    # -------------------------------------------------------------------------
    # 1. Mode 1: Closest First (Legacy Distance-Only)
    # -------------------------------------------------------------------------
    m1_places = sorted(
        places,
        key=lambda p: (
            p.distance_km if p.distance_km is not None else float("inf"),
            p.terrain_category,
            p.osm_type,
            p.osm_id,
        ),
    )
    m1_metrics = compute_metrics(m1_places, rel_map, ideal_scores)

    # -------------------------------------------------------------------------
    # 2. Mode 2: Unfiltered Multi-Factor Ranking (Iteration 10)
    # -------------------------------------------------------------------------
    m2_res = rank_places_by_relevance(places, enforce_eligibility=False)
    m2_places = m2_res.ranked_places
    m2_metrics = compute_metrics(m2_places, rel_map, ideal_scores)

    # -------------------------------------------------------------------------
    # 3. Mode 3: Recommended Mode (Mandatory Eligibility Gate)
    # -------------------------------------------------------------------------
    m3_res = rank_places_by_relevance(places, enforce_eligibility=True)
    m3_places = m3_res.ranked_places
    m3_metrics = compute_metrics(m3_places, rel_map, ideal_scores)
    m3_ineligible_count = m3_res.ineligible_count

    # -------------------------------------------------------------------------
    # 4. Mode 4: Recommended Mode + Presentation Diversity
    # -------------------------------------------------------------------------
    div_res = apply_presentation_diversity(m3_places, limit=10, preserve_input_order=True)
    m4_places = div_res.primary_places
    m4_metrics = compute_metrics(m4_places, rel_map, ideal_scores)

    # -------------------------------------------------------------------------
    # 5. Permutation Stability Verification (50 trials)
    # -------------------------------------------------------------------------
    m3_stable = True
    base_m3_ids = [p.id for p in m3_places]
    rng = random.Random(999)
    for _ in range(50):
        shuffled = list(places)
        rng.shuffle(shuffled)
        shuf_res = rank_places_by_relevance(shuffled, enforce_eligibility=True)
        if [p.id for p in shuf_res.ranked_places] != base_m3_ids:
            m3_stable = False
            break

    # -------------------------------------------------------------------------
    # 6. Latency Scaling on Holdout Suite
    # -------------------------------------------------------------------------
    latency_scaling: Dict[str, float] = {}
    for count in (50, 200, 1000):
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
        _ = rank_places_by_relevance(scale_places, enforce_eligibility=True)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latency_scaling[f"scale_{count}_candidates_ms"] = round(elapsed_ms, 2)

    return {
        "holdout_summary": {
            "total_candidates": len(places),
            "premier_count_4": sum(1 for r in rel_map.values() if r == 4),
            "good_count_3": sum(1 for r in rel_map.values() if r == 3),
            "modest_count_2": sum(1 for r in rel_map.values() if r == 2),
            "low_utility_count_1": sum(1 for r in rel_map.values() if r == 1),
            "restricted_hazard_count_0": sum(1 for r in rel_map.values() if r == 0),
        },
        "mode_1_closest_first_legacy": m1_metrics,
        "mode_2_unfiltered_multifactor": m2_metrics,
        "mode_3_recommended_eligibility_gated": {
            **m3_metrics,
            "ineligible_quarantined_count": m3_ineligible_count,
            "order_stable_50_trials": m3_stable,
        },
        "mode_4_recommended_plus_diversity": m4_metrics,
        "latency_scaling": latency_scaling,
    }


if __name__ == "__main__":
    import json

    results = evaluate_holdout_suite()
    print(json.dumps(results, indent=2))
