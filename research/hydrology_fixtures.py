"""Deterministic adversarial test fixtures for hydrological topology research.

Contains 10 specialized scenarios covering:
1. Main river with sequential continuation segments.
2. Small tributaries joining a larger stream (Strahler confluence).
3. Two parallel streams with no shared nodes (negative spatial proximity test).
4. Canal crossing river via aqueduct without shared nodes (negative crossing test).
5. Degree-three confluence (three tributaries meeting at a single junction).
6. Braided river network with alluvial island (bifurcation + confluence).
7. Missing and degenerate node ID sequences.
8. Network clipped at query boundary.
9. Conflicting relation membership roles.
10. Directed canal cycle (irrigation loop).
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple
from research.hydrology_prototype import WaterwaySegment


def fixture_main_river_sequential() -> List[WaterwaySegment]:
    """1. Main river with 3 sequential continuation segments."""
    return [
        WaterwaySegment(
            id="way/101",
            osm_id=101,
            name="Kaushalya River",
            waterway_type="river",
            node_ids=(101, 102, 103),
            tags={"waterway": "river", "name": "Kaushalya River"},
        ),
        WaterwaySegment(
            id="way/102",
            osm_id=102,
            name="Kaushalya River",
            waterway_type="river",
            node_ids=(103, 104, 105),
            tags={"waterway": "river", "name": "Kaushalya River"},
        ),
        WaterwaySegment(
            id="way/103",
            osm_id=103,
            name="Kaushalya River",
            waterway_type="river",
            node_ids=(105, 106, 107),
            tags={"waterway": "river", "name": "Kaushalya River"},
        ),
    ]


def fixture_river_with_tributaries() -> List[WaterwaySegment]:
    """2. River with small tributaries joining at junctions (Strahler tree)."""
    return [
        # Main river upper
        WaterwaySegment(
            id="way/201",
            osm_id=201,
            name="Kaushalya River",
            waterway_type="river",
            node_ids=(101, 102, 103),
            tags={"waterway": "river", "name": "Kaushalya River"},
        ),
        # Tributary 1 joining at node 103
        WaterwaySegment(
            id="way/202",
            osm_id=202,
            name="North Gully Stream",
            waterway_type="stream",
            node_ids=(201, 202, 103),
            tags={"waterway": "stream", "name": "North Gully Stream"},
        ),
        # Main river middle (after confluence at 103)
        WaterwaySegment(
            id="way/203",
            osm_id=203,
            name="Kaushalya River",
            waterway_type="river",
            node_ids=(103, 104, 105),
            tags={"waterway": "river", "name": "Kaushalya River"},
        ),
        # Tributary 2 joining at node 105
        WaterwaySegment(
            id="way/204",
            osm_id=204,
            name="East Spring Brook",
            waterway_type="stream",
            node_ids=(211, 212, 105),
            tags={"waterway": "stream", "name": "East Spring Brook"},
        ),
        # Main river lower (after confluence at 105)
        WaterwaySegment(
            id="way/205",
            osm_id=205,
            name="Kaushalya River",
            waterway_type="river",
            node_ids=(105, 106, 107),
            tags={"waterway": "river", "name": "Kaushalya River"},
        ),
    ]


def fixture_parallel_streams_disconnected() -> List[WaterwaySegment]:
    """3. Two parallel streams 25m apart with zero shared node IDs."""
    return [
        WaterwaySegment(
            id="way/301",
            osm_id=301,
            name="Sukhna Choe",
            waterway_type="stream",
            node_ids=(301, 302, 303),
            tags={"waterway": "stream", "name": "Sukhna Choe"},
        ),
        WaterwaySegment(
            id="way/302",
            osm_id=302,
            name="Sukhna Choe",
            waterway_type="stream",
            node_ids=(303, 304, 305),
            tags={"waterway": "stream", "name": "Sukhna Choe"},
        ),
        # Parallel stream
        WaterwaySegment(
            id="way/401",
            osm_id=401,
            name="Patiala Ki Rao",
            waterway_type="stream",
            node_ids=(401, 402, 403),
            tags={"waterway": "stream", "name": "Patiala Ki Rao"},
        ),
        WaterwaySegment(
            id="way/402",
            osm_id=402,
            name="Patiala Ki Rao",
            waterway_type="stream",
            node_ids=(403, 404, 405),
            tags={"waterway": "stream", "name": "Patiala Ki Rao"},
        ),
    ]


def fixture_aqueduct_canal_crossing_river() -> List[WaterwaySegment]:
    """4. Canal crossing a river via an aqueduct without shared junction nodes."""
    return [
        # River flowing south
        WaterwaySegment(
            id="way/501",
            osm_id=501,
            name="Ghaggar River",
            waterway_type="river",
            node_ids=(501, 502, 503),
            tags={"waterway": "river", "name": "Ghaggar River"},
        ),
        WaterwaySegment(
            id="way/502",
            osm_id=502,
            name="Ghaggar River",
            waterway_type="river",
            node_ids=(503, 504, 505),
            tags={"waterway": "river", "name": "Ghaggar River"},
        ),
        # Canal on aqueduct crossing west-to-east (distinct nodes at crossing point)
        WaterwaySegment(
            id="way/601",
            osm_id=601,
            name="Sirhind Feeder Canal",
            waterway_type="canal",
            node_ids=(601, 602, 603),
            tags={"waterway": "canal", "name": "Sirhind Feeder Canal", "bridge": "aqueduct", "layer": "1"},
        ),
        WaterwaySegment(
            id="way/602",
            osm_id=602,
            name="Sirhind Feeder Canal",
            waterway_type="canal",
            node_ids=(603, 604, 605),
            tags={"waterway": "canal", "name": "Sirhind Feeder Canal", "bridge": "aqueduct", "layer": "1"},
        ),
    ]


def fixture_degree_three_confluence() -> List[WaterwaySegment]:
    """5. Three streams (orders 1, 2, 2) converging at a single node 750."""
    return [
        # Stream 1 (single segment, order 1)
        WaterwaySegment(
            id="way/701",
            osm_id=701,
            name="Branch Alpha",
            waterway_type="stream",
            node_ids=(701, 702, 750),
            tags={"waterway": "stream", "name": "Branch Alpha"},
        ),
        # Stream 2: order 2 (trib 711 + trib 712 join at 713, then 714 flows to 750)
        WaterwaySegment(
            id="way/711",
            osm_id=711,
            name="Fork Beta 1",
            waterway_type="stream",
            node_ids=(711, 713),
            tags={"waterway": "stream"},
        ),
        WaterwaySegment(
            id="way/712",
            osm_id=712,
            name="Fork Beta 2",
            waterway_type="stream",
            node_ids=(712, 713),
            tags={"waterway": "stream"},
        ),
        WaterwaySegment(
            id="way/713",
            osm_id=713,
            name="Stem Beta",
            waterway_type="stream",
            node_ids=(713, 750),
            tags={"waterway": "stream"},
        ),
        # Stream 3: order 2 (trib 721 + trib 722 join at 723, then 724 flows to 750)
        WaterwaySegment(
            id="way/721",
            osm_id=721,
            name="Fork Gamma 1",
            waterway_type="stream",
            node_ids=(721, 723),
            tags={"waterway": "stream"},
        ),
        WaterwaySegment(
            id="way/722",
            osm_id=722,
            name="Fork Gamma 2",
            waterway_type="stream",
            node_ids=(722, 723),
            tags={"waterway": "stream"},
        ),
        WaterwaySegment(
            id="way/723",
            osm_id=723,
            name="Stem Gamma",
            waterway_type="stream",
            node_ids=(723, 750),
            tags={"waterway": "stream"},
        ),
        # Downstream trunk from degree-3 confluence at 750
        WaterwaySegment(
            id="way/750",
            osm_id=750,
            name="Combined Trunk River",
            waterway_type="river",
            node_ids=(750, 751, 752),
            tags={"waterway": "river", "name": "Combined Trunk River"},
        ),
    ]


def fixture_braided_river_network() -> List[WaterwaySegment]:
    """6. River splitting around an alluvial island and rejoining (bifurcation + confluence)."""
    return [
        # Inflow
        WaterwaySegment(
            id="way/801",
            osm_id=801,
            name="Ghaggar River (Inflow)",
            waterway_type="river",
            node_ids=(800, 801),
            tags={"waterway": "river", "name": "Ghaggar River"},
        ),
        # Left braided channel
        WaterwaySegment(
            id="way/802",
            osm_id=802,
            name="Ghaggar River (Left Channel)",
            waterway_type="river",
            node_ids=(801, 802, 804),
            tags={"waterway": "river", "name": "Ghaggar River"},
        ),
        # Right braided channel
        WaterwaySegment(
            id="way/803",
            osm_id=803,
            name="Ghaggar River (Right Channel)",
            waterway_type="river",
            node_ids=(801, 803, 804),
            tags={"waterway": "river", "name": "Ghaggar River"},
        ),
        # Outflow trunk
        WaterwaySegment(
            id="way/804",
            osm_id=804,
            name="Ghaggar River (Recombined)",
            waterway_type="river",
            node_ids=(804, 805),
            tags={"waterway": "river", "name": "Ghaggar River"},
        ),
    ]


def fixture_missing_and_degenerate_nodes() -> List[WaterwaySegment]:
    """7. Segments with missing or degenerate node sequences."""
    return [
        WaterwaySegment(
            id="way/901",
            osm_id=901,
            name="Corrupted Stream 1",
            waterway_type="stream",
            node_ids=(),
            tags={"waterway": "stream"},
        ),
        WaterwaySegment(
            id="way/902",
            osm_id=902,
            name="Corrupted Stream 2",
            waterway_type="stream",
            node_ids=(901,),  # single node
            tags={"waterway": "stream"},
        ),
    ]


def fixture_boundary_clipped_network() -> List[WaterwaySegment]:
    """8. River segment clipped at search radius boundary."""
    return [
        WaterwaySegment(
            id="way/951",
            osm_id=951,
            name="Truncated Border River",
            waterway_type="river",
            node_ids=(951, 952),
            tags={"waterway": "river"},
            is_clipped_at_boundary=True,
        ),
        WaterwaySegment(
            id="way/952",
            osm_id=952,
            name="Interior River",
            waterway_type="river",
            node_ids=(952, 953),
            tags={"waterway": "river"},
            is_clipped_at_boundary=False,
        ),
    ]


def fixture_conflicting_relations() -> Tuple[List[WaterwaySegment], List[Dict[str, Any]]]:
    """9. Way claimed by two relations with contradictory roles."""
    segments = [
        WaterwaySegment(
            id="way/1001",
            osm_id=1001,
            name="Disputed Waterway Segment",
            waterway_type="stream",
            node_ids=(1001, 1002),
            tags={"waterway": "stream"},
        )
    ]
    relations = [
        {
            "id": 5001,
            "tags": {"name": "Ghaggar Basin Network", "type": "waterway"},
            "members": [{"type": "way", "ref": 1001, "role": "main_stream"}],
        },
        {
            "id": 5002,
            "tags": {"name": "Local Irrigation District", "type": "waterway"},
            "members": [{"type": "way", "ref": 1001, "role": "side_stream"}],
        },
    ]
    return segments, relations


def fixture_cyclic_canal_loop() -> List[WaterwaySegment]:
    """10. Directed circular canal loop (irrigation cycle: 981 -> 982 -> 983 -> 981)."""
    return [
        WaterwaySegment(
            id="way/981",
            osm_id=981,
            name="Canal Loop Part 1",
            waterway_type="canal",
            node_ids=(981, 982),
            tags={"waterway": "canal"},
        ),
        WaterwaySegment(
            id="way/982",
            osm_id=982,
            name="Canal Loop Part 2",
            waterway_type="canal",
            node_ids=(982, 983),
            tags={"waterway": "canal"},
        ),
        WaterwaySegment(
            id="way/983",
            osm_id=983,
            name="Canal Loop Part 3",
            waterway_type="canal",
            node_ids=(983, 981),
            tags={"waterway": "canal"},
        ),
    ]
