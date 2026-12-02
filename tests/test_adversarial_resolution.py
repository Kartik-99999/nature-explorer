"""Automated test suite verifying adversarial identity resolution and presentation diversity.

Locks in findings from the 124-element adversarial OSM dataset:
- Verifies vulnerability of bounding-box proximity on parallel and generic-named features.
- Verifies hard vetoes (generic names, canal crossings, separate lakes, distinct peaks).
- Verifies Solution B (Presentation Diversity) provides 0 false merges, solves result
  starvation, and remains deterministic under input permutations.
"""

from __future__ import annotations

import random
from typing import Dict, List

import pytest

from benchmarks.adversarial_fixtures import generate_adversarial_dataset
from benchmarks.evaluate_adversarial import (
    candidate_1_clustering,
    candidate_2_clustering,
    candidate_3_clustering,
    compute_pairwise_metrics,
    evaluate_top_k,
    solution_b_presentation_diversity,
)
from nature_fast.engine import haversine_m
from services.deduplication import deduplicate_places
from services.normalizer import normalize_elements


@pytest.fixture(scope="module")
def adversarial_data():
    raw_elements, ground_truth = generate_adversarial_dataset()
    elements_by_id = {f"{e.get('type')}/{e.get('id')}": e for e in raw_elements if 'type' in e and 'id' in e}
    places, warnings = normalize_elements(raw_elements)

    origin_lat, origin_lon = 30.7333, 76.7794
    for p in places:
        dist_m = haversine_m(origin_lat, origin_lon, p.latitude, p.longitude)
        p.distance_km = round(dist_m / 1000.0, 3)

    return {
        "raw_elements": raw_elements,
        "ground_truth": ground_truth,
        "elements_by_id": elements_by_id,
        "places": places,
    }


def test_adversarial_dataset_structure(adversarial_data):
    """Verifies adversarial dataset exceeds 120 elements and covers diverse biomes."""
    raw = adversarial_data["raw_elements"]
    gt = adversarial_data["ground_truth"]
    places = adversarial_data["places"]

    assert len(raw) >= 120, f"Expected >= 120 elements, got {len(raw)}"
    assert len(gt) == len(raw), "All raw elements must have ground-truth cluster labels"
    assert len(set(gt.values())) >= 40, "Expected rich ground-truth diversity (>= 40 clusters)"
    assert len(places) >= 115, "Normalization should filter only corrupt elements"


def test_baseline_zero_false_merges_but_severe_starvation(adversarial_data):
    """Baseline ID deduplication has 0 false merges but severe result starvation."""
    places = adversarial_data["places"]
    gt = adversarial_data["ground_truth"]

    cur_places, _ = deduplicate_places(places)
    cur_places.sort(key=lambda p: (p.distance_km if p.distance_km is not None else float("inf"), p.osm_id))

    metrics = compute_pairwise_metrics(cur_places, places, gt)
    assert metrics["false_positives_false_merges"] == 0, "Baseline should never produce false merges"

    top_10 = evaluate_top_k(cur_places, gt, 10)
    assert top_10["ghaggar_slots_consumed"] >= 5, "Baseline should suffer from Ghaggar River monopolizing slots"
    assert top_10["distinct_physical_entities"] <= 6, "Baseline diversity in top 10 should be degraded"


def test_candidate_2_bbox_vulnerability_on_adversarial_suite(adversarial_data):
    """Candidate 2 (bounding-box proximity) causes false merges on parallel & generic features."""
    places = adversarial_data["places"]
    elems = adversarial_data["elements_by_id"]
    gt = adversarial_data["ground_truth"]

    c2_places, c2_uf = candidate_2_clustering(places, elems)
    metrics = compute_pairwise_metrics(c2_places, places, gt, uf_pred=c2_uf)

    # Incurred false merges due to overlapping bounding boxes on parallel waterways
    assert metrics["false_positives_false_merges"] > 0, "Candidate 2 must exhibit bbox false-merge vulnerability"
    assert metrics["local_false_merge_rate"] > 0.05, "Candidate 2 error rate should be noticeable (>5%)"


def test_canal_crossing_river_never_merged(adversarial_data):
    """Canal crossing a river at an intersection must not merge despite bounding-box overlap."""
    places = adversarial_data["places"]
    elems = adversarial_data["elements_by_id"]

    c3_places, c3_uf = candidate_3_clustering(places, elems)

    id_to_idx = {p.id: i for i, p in enumerate(places)}
    # SYL Canal way vs Sukhna Choe way
    syl_idx = id_to_idx.get("way/1400")
    choe_idx = id_to_idx.get("way/1450")

    assert syl_idx is not None and choe_idx is not None
    root_syl = c3_uf.find(syl_idx)
    root_choe = c3_uf.find(choe_idx)
    assert root_syl != root_choe, "Crossing canal and river must never be merged"


def test_generic_named_streams_require_topology_not_name(adversarial_data):
    """Streams sharing only generic names ('Nullah') must not merge across gullies."""
    places = adversarial_data["places"]
    elems = adversarial_data["elements_by_id"]

    c3_places, c3_uf = candidate_3_clustering(places, elems)

    id_to_idx = {p.id: i for i, p in enumerate(places)}
    nullah_a_idx = id_to_idx.get("way/1600")
    nullah_b_idx = id_to_idx.get("way/1610")

    assert nullah_a_idx is not None and nullah_b_idx is not None
    assert c3_uf.find(nullah_a_idx) != c3_uf.find(nullah_b_idx), "Generic nullahs in separate ravines must not merge"


def test_distinct_lakes_remain_isolated(adversarial_data):
    """Distinct waterbodies 150m apart with identical names ('Talai') must not merge."""
    places = adversarial_data["places"]
    elems = adversarial_data["elements_by_id"]

    c3_places, c3_uf = candidate_3_clustering(places, elems)

    id_to_idx = {p.id: i for i, p in enumerate(places)}
    talai_north_idx = id_to_idx.get("way/1800")
    talai_south_idx = id_to_idx.get("way/1810")

    assert talai_north_idx is not None and talai_south_idx is not None
    assert c3_uf.find(talai_north_idx) != c3_uf.find(talai_south_idx), "Separate lakes must never be merged"


def test_solution_b_zero_false_merges_and_complete_diversity(adversarial_data):
    """Solution B (Presentation Diversity) achieves 0 false merges and 100% top-10 diversity."""
    places = adversarial_data["places"]
    gt = adversarial_data["ground_truth"]

    sol_b_places = solution_b_presentation_diversity(places, limit=20)

    # 1. Zero false merges
    metrics = compute_pairwise_metrics(sol_b_places, places, gt)
    assert metrics["false_positives_false_merges"] == 0, "Solution B must have 0 false merges"
    assert metrics["pairwise_precision"] == 1.0

    # 2. Results starvation eliminated
    top_10 = evaluate_top_k(sol_b_places, gt, 10)
    assert top_10["ghaggar_slots_consumed"] == 1, "Ghaggar River must be capped to 1 slot in top 10"
    assert top_10["distinct_physical_entities"] == 10, "Top 10 should display 10 distinct entities"
    assert top_10["distinct_terrain_categories"] >= 5, "Top 10 should span >= 5 terrain categories"


def test_solution_b_input_order_stability(adversarial_data):
    """Solution B must produce identical top-20 results regardless of input permutations."""
    places = adversarial_data["places"]
    ref_b = [p.id for p in solution_b_presentation_diversity(places, limit=20)]

    rng = random.Random(1337)
    for _ in range(5):
        shuffled = list(places)
        rng.shuffle(shuffled)
        shuffled_res = [p.id for p in solution_b_presentation_diversity(shuffled, limit=20)]
        assert shuffled_res == ref_b, "Solution B must be completely deterministic under permutation"
