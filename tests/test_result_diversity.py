"""Unit and integration tests for result diversity and geometry-aware identity resolution.

Verifies:
1. Production deduplication baseline preserves unique OSM entities without heuristic merges.
2. Candidate geometry-aware clustering achieves zero false merges across synthetic adversarial fixtures.
3. Separate nearby lakes (Sukhna Lake vs Regulating Basin) remain strictly distinct.
4. Distant rivers with identical names (35 km away) are never merged.
5. Unnamed streams across different valleys are never merged.
6. Distinct hill peaks are never merged.
7. Bounding-box and topological proximity merges contiguous linear river ways into a single unified feature.
"""

from __future__ import annotations

import pytest

from benchmarks.evaluate_diversity import (
    candidate_geometry_aware_clustering,
    run_evaluation,
)
from benchmarks.synthetic_fixtures import generate_synthetic_diversity_dataset
from nature_fast.engine import haversine_m
from services.deduplication import deduplicate_places
from services.normalizer import normalize_elements


def test_synthetic_diversity_dataset_generation():
    """Verify synthetic dataset produces expected valid and malformed elements."""
    raw_elements, ground_truth = generate_synthetic_diversity_dataset()
    assert len(raw_elements) == 31
    assert len(ground_truth) == 28  # 3 malformed elements without valid ground truth

    places, warnings = normalize_elements(raw_elements)
    assert len(places) == 28
    assert len(warnings) >= 3  # Malformed elements flagged


def test_production_deduplication_preserves_all_distinct_osm_ids():
    """Current production deduplication strictly preserves every unique OSM entity."""
    raw_elements, _ = generate_synthetic_diversity_dataset()
    places, _ = normalize_elements(raw_elements)
    deduped, dup_count = deduplicate_places(places)

    assert len(deduped) == 28
    assert dup_count == 0


def test_candidate_clustering_zero_false_merges():
    """Candidate clustering must have zero false merges across all test biomes."""
    eval_results = run_evaluation()
    c2 = eval_results["candidate_2_endpoint_geometry"]

    assert c2["false_merges"] == 0
    # Candidate 2 consolidates 12 Ghaggar segments into 1, reducing total count to 17
    assert c2["retained_count"] == 17
    # Physical clusters in Top 20 reaches 10 out of 10 (100% of physical features)
    assert c2["k20_diversity"]["distinct_physical_clusters"] == 10


def test_separate_nearby_lakes_remain_distinct():
    """Two distinct lakes 400m apart must never be merged even if both are lakes."""
    raw_elements, _ = generate_synthetic_diversity_dataset()
    elements_by_id = {f"{e.get('type')}/{e.get('id')}": e for e in raw_elements if 'type' in e and 'id' in e}
    places, _ = normalize_elements(raw_elements)

    clustered = candidate_geometry_aware_clustering(places, elements_by_id=elements_by_id, use_endpoints=True)
    clustered_ids = {p.id for p in clustered}

    # Both Sukhna Lake (way/4001) and Sukhna Regulating Basin (way/4002) must be present
    assert "way/4001" in clustered_ids
    assert "way/4002" in clustered_ids


def test_distant_identically_named_rivers_never_merged():
    """Rivers with identical names separated by 35 km must never be merged."""
    raw_elements, _ = generate_synthetic_diversity_dataset()
    elements_by_id = {f"{e.get('type')}/{e.get('id')}": e for e in raw_elements if 'type' in e and 'id' in e}
    places, _ = normalize_elements(raw_elements)

    clustered = candidate_geometry_aware_clustering(places, elements_by_id=elements_by_id, use_endpoints=True)
    clustered_ids = {p.id for p in clustered}

    # Main Ghaggar river consolidated into one (way/1001)
    assert "way/1001" in clustered_ids
    # Distant tributary consolidated into its own cluster (way/1051)
    assert "way/1051" in clustered_ids


def test_distinct_hill_peaks_never_merged():
    """Hill peaks are point features and must never be clustered together."""
    raw_elements, _ = generate_synthetic_diversity_dataset()
    elements_by_id = {f"{e.get('type')}/{e.get('id')}": e for e in raw_elements if 'type' in e and 'id' in e}
    places, _ = normalize_elements(raw_elements)

    clustered = candidate_geometry_aware_clustering(places, elements_by_id=elements_by_id, use_endpoints=True)
    clustered_ids = {p.id for p in clustered}

    assert "node/5001" in clustered_ids
    assert "node/5002" in clustered_ids
    assert "node/5003" in clustered_ids


def test_unnamed_streams_in_different_valleys_not_merged():
    """Unnamed streams separated by 10 km must never merge into a single phantom stream."""
    raw_elements, _ = generate_synthetic_diversity_dataset()
    elements_by_id = {f"{e.get('type')}/{e.get('id')}": e for e in raw_elements if 'type' in e and 'id' in e}
    places, _ = normalize_elements(raw_elements)

    clustered = candidate_geometry_aware_clustering(places, elements_by_id=elements_by_id, use_endpoints=True)
    clustered_ids = {p.id for p in clustered}

    # Stream A consolidated into way/2001
    assert "way/2001" in clustered_ids
    # Stream B consolidated into way/2011
    assert "way/2011" in clustered_ids
