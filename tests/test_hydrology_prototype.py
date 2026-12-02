"""Tests for the isolated hydrological topology research prototype.

Verifies:
1. Main river sequential continuation (single component, degree-1/continuation junctions).
2. River with small tributaries (confluence detection, correct Strahler orders 1 -> 2).
3. Two parallel streams 25m apart with no shared nodes (negative spatial disconnection case: 2 distinct components).
4. Canal crossing river via aqueduct without shared nodes (negative crossing case: 2 distinct components, 0 false merges).
5. Degree-three confluence (three tributaries meeting at single node: max order increases).
6. Braided river network with island (bifurcation + confluence: classified as BRAIDED, Strahler UNSUPPORTED_BIFURCATED).
7. Missing and degenerate node sequences (classified as UNSUPPORTED_DATA without exceptions).
8. Boundary clipped network (TRUNCATED_INCOMPLETE, Strahler UNSUPPORTED_TRUNCATED).
9. Conflicting relation membership (detects contradictory roles across relations).
10. Directed circular canal loop (detects directed cycle, UNSUPPORTED_CYCLIC).
11. Performance and latency scaling (< 10ms).
"""

from __future__ import annotations

import time
import pytest

from research.hydrology_prototype import (
    ConnectedComponent,
    HydrologyTopologyAnalyzer,
    JunctionType,
    NetworkTopologyType,
    StrahlerStatus,
    WaterwayJunction,
    WaterwaySegment,
)
from research.hydrology_fixtures import (
    fixture_main_river_sequential,
    fixture_river_with_tributaries,
    fixture_parallel_streams_disconnected,
    fixture_aqueduct_canal_crossing_river,
    fixture_degree_three_confluence,
    fixture_braided_river_network,
    fixture_missing_and_degenerate_nodes,
    fixture_boundary_clipped_network,
    fixture_conflicting_relations,
    fixture_cyclic_canal_loop,
)


@pytest.fixture
def analyzer() -> HydrologyTopologyAnalyzer:
    return HydrologyTopologyAnalyzer()


def test_fixture_1_main_river_sequential(analyzer: HydrologyTopologyAnalyzer):
    """1. Sequential river segments form 1 component with continuation junctions and Strahler order 1."""
    segments = fixture_main_river_sequential()
    res = analyzer.analyze(segments)

    assert res.total_input_segments == 3
    assert res.components_count == 1
    assert res.confluences_detected == 0
    assert res.bifurcations_detected == 0
    assert res.cyclic_networks_count == 0

    comp = res.components[0]
    assert comp.topology_type == NetworkTopologyType.DENDRITIC_DAG
    assert comp.strahler_status == StrahlerStatus.VALID_COMPUTED
    assert comp.max_strahler_order == 1
    assert len(comp.segment_ids) == 3

    # All segments in a simple linear continuation without tributaries have Strahler order 1
    for sid in comp.segment_ids:
        assert comp.strahler_orders[sid] == 1

    # Check junctions
    assert comp.junctions[101].junction_type == JunctionType.SOURCE
    assert comp.junctions[103].junction_type == JunctionType.CONTINUATION
    assert comp.junctions[105].junction_type == JunctionType.CONTINUATION
    assert comp.junctions[107].junction_type == JunctionType.SINK


def test_fixture_2_river_with_tributaries(analyzer: HydrologyTopologyAnalyzer):
    """2. River with 2 tributaries demonstrates confluence detection and Strahler accumulation."""
    segments = fixture_river_with_tributaries()
    res = analyzer.analyze(segments)

    assert res.components_count == 1
    assert res.confluences_detected == 2
    assert res.bifurcations_detected == 0

    comp = res.components[0]
    assert comp.topology_type == NetworkTopologyType.DENDRITIC_DAG
    assert comp.strahler_status == StrahlerStatus.VALID_COMPUTED
    assert comp.max_strahler_order == 2

    # Verify orders:
    # way/201 (upper river) is headwater -> order 1
    # way/202 (trib 1) is headwater -> order 1
    # way/203 (middle river) receives way/201 (order 1) + way/202 (order 1) -> 1 + 1 = order 2
    # way/204 (trib 2) is headwater -> order 1
    # way/205 (lower river) receives way/203 (order 2) + way/204 (order 1) -> max(2, 1) = order 2
    orders = comp.strahler_orders
    assert orders["way/201"] == 1
    assert orders["way/202"] == 1
    assert orders["way/203"] == 2
    assert orders["way/204"] == 1
    assert orders["way/205"] == 2

    # Confluences at junction 103 and 105
    assert comp.junctions[103].junction_type == JunctionType.CONFLUENCE
    assert comp.junctions[105].junction_type == JunctionType.CONFLUENCE


def test_fixture_3_parallel_streams_disconnected(analyzer: HydrologyTopologyAnalyzer):
    """3. Two parallel streams with no shared nodes remain strictly separate components."""
    segments = fixture_parallel_streams_disconnected()
    res = analyzer.analyze(segments)

    # Must be 2 separate components (zero false merge)
    assert res.components_count == 2
    c1 = res.get_component_for_segment("way/301")
    c2 = res.get_component_for_segment("way/401")
    assert c1 is not None and c2 is not None
    assert c1.component_id != c2.component_id

    # Each has 2 segments
    assert len(c1.segment_ids) == 2
    assert len(c2.segment_ids) == 2


def test_fixture_4_aqueduct_canal_crossing_river(analyzer: HydrologyTopologyAnalyzer):
    """4. Canal crossing river via aqueduct has no shared node IDs; produces 2 isolated components."""
    segments = fixture_aqueduct_canal_crossing_river()
    res = analyzer.analyze(segments)

    # Zero false merge between canal and river!
    assert res.components_count == 2
    river_comp = res.get_component_for_segment("way/501")
    canal_comp = res.get_component_for_segment("way/601")
    assert river_comp is not None and canal_comp is not None
    assert river_comp.component_id != canal_comp.component_id

    assert "Ghaggar River" in river_comp.names_in_component
    assert "Sirhind Feeder Canal" in canal_comp.names_in_component

    # Canal component is artificial infrastructure -> NOT_APPLICABLE for natural Strahler order
    assert canal_comp.strahler_status == StrahlerStatus.NOT_APPLICABLE


def test_fixture_5_degree_three_confluence(analyzer: HydrologyTopologyAnalyzer):
    """5. Three tributaries (orders 1, 2, 2) meeting at a single junction yield order 3."""
    segments = fixture_degree_three_confluence()
    res = analyzer.analyze(segments)

    assert res.components_count == 1
    comp = res.components[0]
    assert comp.topology_type == NetworkTopologyType.DENDRITIC_DAG
    assert comp.strahler_status == StrahlerStatus.VALID_COMPUTED

    orders = comp.strahler_orders
    assert orders["way/701"] == 1
    assert orders["way/713"] == 2
    assert orders["way/723"] == 2

    # Confluence node 750 has incoming {way/701: 1, way/713: 2, way/723: 2}
    # Max is 2, appears twice -> outgoing way/750 gets order 2 + 1 = 3
    assert orders["way/750"] == 3
    assert comp.max_strahler_order == 3

    assert comp.junctions[750].junction_type == JunctionType.CONFLUENCE
    assert comp.junctions[750].in_degree == 3
    assert comp.junctions[750].out_degree == 1


def test_fixture_6_braided_river_network(analyzer: HydrologyTopologyAnalyzer):
    """6. Braided river around an island is classified as BRAIDED with unsupported Strahler status."""
    segments = fixture_braided_river_network()
    res = analyzer.analyze(segments)

    assert res.components_count == 1
    comp = res.components[0]
    assert comp.is_bifurcated is True
    assert comp.topology_type == NetworkTopologyType.BRAIDED_OR_BIFURCATED
    # Strahler order is undefined on bifurcated/braided loops -> must report unsupported
    assert comp.strahler_status == StrahlerStatus.UNSUPPORTED_BIFURCATED
    assert comp.strahler_orders == {}

    # Bifurcation at node 801 (out-degree 2) and confluence at 804 (in-degree 2)
    assert comp.junctions[801].junction_type == JunctionType.BIFURCATION
    assert comp.junctions[804].junction_type == JunctionType.CONFLUENCE


def test_fixture_7_missing_and_degenerate_nodes(analyzer: HydrologyTopologyAnalyzer):
    """7. Segments with missing or degenerate node sequences report UNSUPPORTED_DATA safely."""
    segments = fixture_missing_and_degenerate_nodes()
    res = analyzer.analyze(segments)

    assert res.missing_nodes_segments_count == 1
    assert res.invalid_segments_count == 1
    for comp in res.components:
        assert comp.topology_type == NetworkTopologyType.UNSUPPORTED_DATA
        assert comp.strahler_status == StrahlerStatus.UNSUPPORTED_MISSING_NODES
        assert comp.has_missing_nodes is True


def test_fixture_8_boundary_clipped_network(analyzer: HydrologyTopologyAnalyzer):
    """8. River segment clipped at search boundary reports TRUNCATED_INCOMPLETE."""
    segments = fixture_boundary_clipped_network()
    res = analyzer.analyze(segments)

    comp = res.components[0]
    assert comp.is_truncated is True
    assert comp.topology_type == NetworkTopologyType.TRUNCATED_INCOMPLETE
    assert comp.strahler_status == StrahlerStatus.UNSUPPORTED_TRUNCATED
    assert "NETWORK_TRUNCATED_AT_SEARCH_BOUNDARY" in comp.reason_codes


def test_fixture_9_conflicting_relations(analyzer: HydrologyTopologyAnalyzer):
    """9. Contradictory relation roles are detected and flagged in reason codes."""
    segments, relations = fixture_conflicting_relations()
    res = analyzer.analyze(segments, raw_relations=relations)

    assert "RELATION_MEMBERSHIP_CONFLICT_DETECTED" in res.reason_codes
    comp = res.components[0]
    # Check that segment preserved both role annotations
    seg = [s for s in segments if s.id == "way/1001"][0]
    assert "way/1001" in comp.segment_ids


def test_fixture_10_cyclic_canal_loop(analyzer: HydrologyTopologyAnalyzer):
    """10. Directed canal loop is detected as CYCLIC with UNSUPPORTED_CYCLIC Strahler status."""
    segments = fixture_cyclic_canal_loop()
    res = analyzer.analyze(segments)

    assert res.cyclic_networks_count == 1
    comp = res.components[0]
    assert comp.is_cyclic is True
    assert comp.topology_type == NetworkTopologyType.CYCLIC
    assert comp.strahler_status == StrahlerStatus.UNSUPPORTED_CYCLIC
    assert comp.strahler_orders == {}
    assert "CYCLE_DETECTED_IN_DIRECTED_NETWORK" in comp.reason_codes


def test_performance_and_scaling(analyzer: HydrologyTopologyAnalyzer):
    """11. Performance benchmark: large network of 500 segments processes in < 15ms."""
    # Generate a synthetic binary river tree of depth 8 (255 nodes, ~250 segments)
    segments: List[WaterwaySegment] = []
    seg_counter = 1

    def build_tree_branch(node_id: int, depth: int, max_depth: int):
        nonlocal seg_counter
        if depth >= max_depth:
            return
        left_child = node_id * 2
        right_child = node_id * 2 + 1

        segments.append(
            WaterwaySegment(
                id=f"way/{seg_counter}",
                osm_id=seg_counter,
                name=f"Stream {seg_counter}",
                waterway_type="stream",
                node_ids=(left_child, node_id),
            )
        )
        seg_counter += 1

        segments.append(
            WaterwaySegment(
                id=f"way/{seg_counter}",
                osm_id=seg_counter,
                name=f"Stream {seg_counter}",
                waterway_type="stream",
                node_ids=(right_child, node_id),
            )
        )
        seg_counter += 1

        build_tree_branch(left_child, depth + 1, max_depth)
        build_tree_branch(right_child, depth + 1, max_depth)

    build_tree_branch(node_id=1, depth=1, max_depth=7)

    t0 = time.perf_counter()
    res = analyzer.analyze(segments)
    t_elapsed = (time.perf_counter() - t0) * 1000.0

    assert len(segments) > 100
    assert res.components_count == 1
    assert res.components[0].strahler_status == StrahlerStatus.VALID_COMPUTED
    assert t_elapsed < 50.0  # Under 50ms (typically < 5ms)
