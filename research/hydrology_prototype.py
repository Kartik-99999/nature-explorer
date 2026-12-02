"""Isolated Hydrological Topology Research Prototype for Nature Explorer.

This module investigates whether graph-based hydrological topology (shared OSM
endpoint node IDs, directed acyclic drainage networks, junction degree, and
Strahler stream order) can reliably improve waterway classification without
falling into heuristic false merges or unvalidated score collapse.

NON-NEGOTIABLE GUARDRAIL:
This module is strictly an OFFLINE RESEARCH PROTOTYPE. It is NOT integrated into
production search, ranking, or overpass client pipelines.
"""

from __future__ import annotations

import collections
from dataclasses import dataclass, field
from enum import Enum
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple


class JunctionType(str, Enum):
    """Hydrological classification of a waterway network junction."""

    SOURCE = "SOURCE"                # In-degree = 0, Out-degree >= 1 (Headwater spring/source)
    SINK = "SINK"                    # In-degree >= 1, Out-degree = 0 (Terminal outlet/lake/sea)
    CONTINUATION = "CONTINUATION"    # In-degree = 1, Out-degree = 1 (Sequential flow seam)
    CONFLUENCE = "CONFLUENCE"        # In-degree >= 2, Out-degree = 1 (Tributaries joining trunk)
    BIFURCATION = "BIFURCATION"      # In-degree = 1, Out-degree >= 2 (Delta split, canal intake, fork)
    COMPLEX = "COMPLEX"              # In-degree >= 2, Out-degree >= 2 (Braided cross-junction)
    ISOLATED = "ISOLATED"            # In-degree = 0, Out-degree = 0 (Disconnected node)


class NetworkTopologyType(str, Enum):
    """Topological characterization of a connected waterway component."""

    DENDRITIC_DAG = "DENDRITIC_DAG"                    # Valid directed acyclic drainage tree (tree/confluences only)
    BRAIDED_OR_BIFURCATED = "BRAIDED_OR_BIFURCATED"    # Contains divergent forks, deltas, or anabranches
    CYCLIC = "CYCLIC"                                  # Contains directed loops (e.g. irrigation loops, reversed ways)
    INVERTED_OR_CONFLICTED = "INVERTED_OR_CONFLICTED"  # Inconsistent directions or conflicting relation roles
    TRUNCATED_INCOMPLETE = "TRUNCATED_INCOMPLETE"      # Clipped by query boundary; terminal status unverified
    ISOLATED_SEGMENTS = "ISOLATED_SEGMENTS"            # Single or disjoint segments without network confluence
    UNSUPPORTED_DATA = "UNSUPPORTED_DATA"              # Missing node IDs or degenerate geometry


class StrahlerStatus(str, Enum):
    """Validation status for Strahler stream ordering."""

    VALID_COMPUTED = "VALID_COMPUTED"                      # Cleanly computed on valid dendritic DAG
    UNSUPPORTED_CYCLIC = "UNSUPPORTED_CYCLIC"              # Undefined: network contains directed cycle
    UNSUPPORTED_BIFURCATED = "UNSUPPORTED_BIFURCATED"      # Undefined: network branches/splits (non-dendritic)
    UNSUPPORTED_TRUNCATED = "UNSUPPORTED_TRUNCATED"        # Uncertain: boundary clipping breaks network completeness
    UNSUPPORTED_MISSING_NODES = "UNSUPPORTED_MISSING_NODES"# Cannot compute: node ID sequences missing from data
    NOT_APPLICABLE = "NOT_APPLICABLE"                      # Artificial infrastructure (canal/drain) or empty


@dataclass(frozen=True)
class WaterwaySegment:
    """Represents a single OpenStreetMap waterway way segment with explicit topology."""

    id: str
    osm_id: int
    osm_type: str = "way"
    name: Optional[str] = None
    waterway_type: str = "stream"
    node_ids: Tuple[int, ...] = field(default_factory=tuple)
    tags: Dict[str, str] = field(default_factory=dict)
    coordinates: Optional[Tuple[Tuple[float, float], ...]] = None
    is_clipped_at_boundary: bool = False
    relation_roles: Dict[str, str] = field(default_factory=dict)

    @property
    def start_node(self) -> Optional[int]:
        """Upstream origin node ID (by OSM digitizing convention)."""
        return self.node_ids[0] if len(self.node_ids) >= 2 else None

    @property
    def end_node(self) -> Optional[int]:
        """Downstream terminal node ID (by OSM digitizing convention)."""
        return self.node_ids[-1] if len(self.node_ids) >= 2 else None

    @property
    def is_valid_topology(self) -> bool:
        """True if way has at least two valid node IDs to establish direction."""
        return len(self.node_ids) >= 2

    @property
    def is_artificial(self) -> bool:
        """True if the waterway is tagged as artificial infrastructure."""
        return self.waterway_type in ("canal", "drain", "ditch") or self.tags.get("waterway") in (
            "canal",
            "drain",
            "ditch",
        )


@dataclass(frozen=True)
class WaterwayJunction:
    """Topological junction in a waterway network."""

    node_id: int
    junction_type: JunctionType
    in_way_ids: Tuple[str, ...]
    out_way_ids: Tuple[str, ...]
    total_degree: int
    coordinates: Optional[Tuple[float, float]] = None

    @property
    def in_degree(self) -> int:
        return len(self.in_way_ids)

    @property
    def out_degree(self) -> int:
        return len(self.out_way_ids)


@dataclass(frozen=True)
class ConnectedComponent:
    """A topologically isolated connected component of waterway segments."""

    component_id: int
    segment_ids: Tuple[str, ...]
    node_ids: Tuple[int, ...]
    topology_type: NetworkTopologyType
    is_cyclic: bool
    is_bifurcated: bool
    is_truncated: bool
    has_missing_nodes: bool
    strahler_status: StrahlerStatus
    strahler_orders: Dict[str, int]
    max_strahler_order: Optional[int]
    junctions: Dict[int, WaterwayJunction]
    names_in_component: Tuple[str, ...]
    reason_codes: Tuple[str, ...]


@dataclass(frozen=True)
class HydrologicalAnalysisResult:
    """Complete diagnostic outcome of topological network resolution."""

    total_input_segments: int
    valid_segments_count: int
    missing_nodes_segments_count: int
    invalid_segments_count: int
    components_count: int
    components: Tuple[ConnectedComponent, ...]
    segment_to_component: Dict[str, int]
    confluences_detected: int
    bifurcations_detected: int
    cyclic_networks_count: int
    supported_strahler_count: int
    unsupported_strahler_count: int
    reason_codes: Tuple[str, ...]
    execution_time_ms: float

    def get_component_for_segment(self, segment_id: str) -> Optional[ConnectedComponent]:
        cid = self.segment_to_component.get(segment_id)
        if cid is None or cid >= len(self.components):
            return None
        return self.components[cid]


class HydrologyTopologyAnalyzer:
    """Stateless topological analyzer for OpenStreetMap waterway networks.

    Features:
    - Shared OSM endpoint node ID graph construction.
    - Component partitioning via graph traversal (zero false merges for crossing aqueducts).
    - Junction degree and confluence detection.
    - Cycle and bifurcation detection.
    - Strahler stream ordering on verified dendritic DAGs.
    - Explicit unsupported/uncertain fallback behavior.
    """

    def analyze(
        self,
        segments: Sequence[WaterwaySegment],
        raw_relations: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> HydrologicalAnalysisResult:
        """Analyze a collection of waterway segments and optional relations."""
        t_start = time.perf_counter()
        reasons: List[str] = []

        total_input = len(segments)
        valid_segments: List[WaterwaySegment] = []
        missing_nodes_count = 0
        invalid_count = 0

        # 1. Parse relation roles if present
        segment_relation_roles: Dict[str, Dict[str, str]] = collections.defaultdict(dict)
        relation_conflicts: List[str] = []
        if raw_relations:
            for rel in raw_relations:
                rel_id = rel.get("id")
                rel_tags = rel.get("tags", {})
                rel_name = rel_tags.get("name", f"rel_{rel_id}")
                members = rel.get("members", [])
                for m in members:
                    if m.get("type") == "way":
                        way_id = f"way/{m.get('ref')}"
                        role = m.get("role", "member") or "member"
                        if way_id in segment_relation_roles:
                            existing_roles = set(segment_relation_roles[way_id].values())
                            if existing_roles and role not in existing_roles:
                                relation_conflicts.append(
                                    f"Conflict on {way_id}: existing roles {existing_roles} vs {role} in {rel_name}"
                                )
                        segment_relation_roles[way_id][rel_name] = role

        if relation_conflicts:
            reasons.append("RELATION_MEMBERSHIP_CONFLICT_DETECTED")

        # 2. Validate input segments and attach relation roles
        processed_segments: List[WaterwaySegment] = []
        for s in segments:
            if not s.node_ids:
                missing_nodes_count += 1
                processed_segments.append(s)
            elif len(s.node_ids) < 2:
                invalid_count += 1
                processed_segments.append(s)
            else:
                # Attach relation roles if available
                roles = dict(s.relation_roles)
                if s.id in segment_relation_roles:
                    roles.update(segment_relation_roles[s.id])
                
                updated_s = WaterwaySegment(
                    id=s.id,
                    osm_id=s.osm_id,
                    osm_type=s.osm_type,
                    name=s.name,
                    waterway_type=s.waterway_type,
                    node_ids=s.node_ids,
                    tags=s.tags,
                    coordinates=s.coordinates,
                    is_clipped_at_boundary=s.is_clipped_at_boundary,
                    relation_roles=roles,
                )
                valid_segments.append(updated_s)
                processed_segments.append(updated_s)

        if missing_nodes_count > 0:
            reasons.append("SEGMENTS_MISSING_EXPLICIT_NODE_IDS")

        # 3. Partition into connected components using shared node IDs
        components, seg_to_comp = self._partition_connected_components(processed_segments)

        # 4. Analyze each connected component
        analyzed_components: List[ConnectedComponent] = []
        confluences_count = 0
        bifurcations_count = 0
        cyclic_count = 0
        supported_strahler = 0
        unsupported_strahler = 0

        for comp_idx, comp_segs in enumerate(components):
            c_res = self._analyze_single_component(comp_idx, comp_segs)
            analyzed_components.append(c_res)

            for j in c_res.junctions.values():
                if j.junction_type == JunctionType.CONFLUENCE:
                    confluences_count += 1
                elif j.junction_type == JunctionType.BIFURCATION:
                    bifurcations_count += 1

            if c_res.is_cyclic:
                cyclic_count += 1

            if c_res.strahler_status == StrahlerStatus.VALID_COMPUTED:
                supported_strahler += 1
            else:
                unsupported_strahler += 1

        t_elapsed_ms = (time.perf_counter() - t_start) * 1000.0

        return HydrologicalAnalysisResult(
            total_input_segments=total_input,
            valid_segments_count=len(valid_segments),
            missing_nodes_segments_count=missing_nodes_count,
            invalid_segments_count=invalid_count,
            components_count=len(analyzed_components),
            components=tuple(analyzed_components),
            segment_to_component=seg_to_comp,
            confluences_detected=confluences_count,
            bifurcations_detected=bifurcations_count,
            cyclic_networks_count=cyclic_count,
            supported_strahler_count=supported_strahler,
            unsupported_strahler_count=unsupported_strahler,
            reason_codes=tuple(reasons),
            execution_time_ms=t_elapsed_ms,
        )

    def _partition_connected_components(
        self,
        segments: Sequence[WaterwaySegment],
    ) -> Tuple[List[List[WaterwaySegment]], Dict[str, int]]:
        """Partition segments into disjoint components based on explicit shared nodes."""
        node_to_segments: Dict[int, List[WaterwaySegment]] = collections.defaultdict(list)
        for s in segments:
            for nid in s.node_ids:
                node_to_segments[nid].append(s)

        visited_seg_ids: Set[str] = set()
        components: List[List[WaterwaySegment]] = []
        seg_to_comp: Dict[str, int] = {}

        for s in segments:
            if s.id in visited_seg_ids:
                continue

            comp: List[WaterwaySegment] = []
            queue: collections.deque[WaterwaySegment] = collections.deque([s])
            visited_seg_ids.add(s.id)

            while queue:
                curr = queue.popleft()
                comp.append(curr)

                # Find all neighbor segments that share any node with curr
                for nid in curr.node_ids:
                    for neighbor in node_to_segments[nid]:
                        if neighbor.id not in visited_seg_ids:
                            visited_seg_ids.add(neighbor.id)
                            queue.append(neighbor)

            comp_idx = len(components)
            for cs in comp:
                seg_to_comp[cs.id] = comp_idx
            components.append(comp)

        return components, seg_to_comp

    def _analyze_single_component(
        self,
        component_id: int,
        segments: Sequence[WaterwaySegment],
    ) -> ConnectedComponent:
        """Analyze topology, junctions, cycles, and Strahler order for one component."""
        comp_reasons: List[str] = []
        seg_ids = tuple(s.id for s in segments)
        all_nodes: Set[int] = set()
        names: Set[str] = set()
        has_missing_nodes = False
        is_truncated = False

        for s in segments:
            if not s.is_valid_topology:
                has_missing_nodes = True
            all_nodes.update(s.node_ids)
            if s.name:
                names.add(s.name)
            if s.is_clipped_at_boundary:
                is_truncated = True

        if has_missing_nodes:
            comp_reasons.append("COMPONENT_HAS_MISSING_NODE_IDS")
            return ConnectedComponent(
                component_id=component_id,
                segment_ids=seg_ids,
                node_ids=tuple(sorted(all_nodes)),
                topology_type=NetworkTopologyType.UNSUPPORTED_DATA,
                is_cyclic=False,
                is_bifurcated=False,
                is_truncated=is_truncated,
                has_missing_nodes=True,
                strahler_status=StrahlerStatus.UNSUPPORTED_MISSING_NODES,
                strahler_orders={},
                max_strahler_order=None,
                junctions={},
                names_in_component=tuple(sorted(names)),
                reason_codes=tuple(comp_reasons),
            )

        # 1. Map endpoint connectivity and junctions
        node_incoming_ways: Dict[int, List[str]] = collections.defaultdict(list)
        node_outgoing_ways: Dict[int, List[str]] = collections.defaultdict(list)

        for s in segments:
            if s.start_node is not None and s.end_node is not None:
                node_outgoing_ways[s.start_node].append(s.id)
                node_incoming_ways[s.end_node].append(s.id)

        junctions: Dict[int, WaterwayJunction] = {}
        for nid in all_nodes:
            in_ways = tuple(node_incoming_ways[nid])
            out_ways = tuple(node_outgoing_ways[nid])
            in_deg = len(in_ways)
            out_deg = len(out_ways)
            tot_deg = in_deg + out_deg

            if in_deg == 0 and out_deg >= 1:
                j_type = JunctionType.SOURCE
            elif in_deg >= 1 and out_deg == 0:
                j_type = JunctionType.SINK
            elif in_deg == 1 and out_deg == 1:
                j_type = JunctionType.CONTINUATION
            elif in_deg >= 2 and out_deg == 1:
                j_type = JunctionType.CONFLUENCE
            elif in_deg == 1 and out_deg >= 2:
                j_type = JunctionType.BIFURCATION
            elif in_deg >= 2 and out_deg >= 2:
                j_type = JunctionType.COMPLEX
            else:
                j_type = JunctionType.ISOLATED

            junctions[nid] = WaterwayJunction(
                node_id=nid,
                junction_type=j_type,
                in_way_ids=in_ways,
                out_way_ids=out_ways,
                total_degree=tot_deg,
            )

        # 2. Build directed segment adjacency: A -> B iff A.end_node == B.start_node
        way_adj: Dict[str, List[str]] = collections.defaultdict(list)
        way_in_degree: Dict[str, int] = collections.defaultdict(int)
        for sid in seg_ids:
            way_in_degree[sid] = 0

        for s in segments:
            if s.end_node is not None:
                for downstream_id in node_outgoing_ways[s.end_node]:
                    if downstream_id != s.id:
                        way_adj[s.id].append(downstream_id)
                        way_in_degree[downstream_id] += 1

        # 3. Detect directed cycles via Kahn's algorithm
        kahn_queue: collections.deque[str] = collections.deque(
            [sid for sid in seg_ids if way_in_degree[sid] == 0]
        )
        visited_in_order: List[str] = []
        curr_in_degree = dict(way_in_degree)

        while kahn_queue:
            curr_id = kahn_queue.popleft()
            visited_in_order.append(curr_id)
            for downstream in way_adj[curr_id]:
                curr_in_degree[downstream] -= 1
                if curr_in_degree[downstream] == 0:
                    kahn_queue.append(downstream)

        is_cyclic = len(visited_in_order) < len(seg_ids)
        if is_cyclic:
            comp_reasons.append("CYCLE_DETECTED_IN_DIRECTED_NETWORK")

        # 4. Check for bifurcations / branching channels
        is_bifurcated = any(
            j.junction_type in (JunctionType.BIFURCATION, JunctionType.COMPLEX)
            for j in junctions.values()
        )
        if is_bifurcated:
            comp_reasons.append("BIFURCATION_OR_BRAIDED_CHANNELS_DETECTED")

        # 5. Check artificial status
        all_artificial = all(s.is_artificial for s in segments)
        if all_artificial:
            comp_reasons.append("ARTIFICIAL_INFRASTRUCTURE_EXCLUDED_FROM_STRAHLER")

        # 6. Determine network topology type
        if is_cyclic:
            topo_type = NetworkTopologyType.CYCLIC
            strahler_status = StrahlerStatus.UNSUPPORTED_CYCLIC
        elif is_bifurcated:
            topo_type = NetworkTopologyType.BRAIDED_OR_BIFURCATED
            strahler_status = StrahlerStatus.UNSUPPORTED_BIFURCATED
        elif is_truncated:
            topo_type = NetworkTopologyType.TRUNCATED_INCOMPLETE
            strahler_status = StrahlerStatus.UNSUPPORTED_TRUNCATED
            comp_reasons.append("NETWORK_TRUNCATED_AT_SEARCH_BOUNDARY")
        elif all_artificial:
            topo_type = NetworkTopologyType.DENDRITIC_DAG
            strahler_status = StrahlerStatus.NOT_APPLICABLE
        elif len(segments) == 1:
            topo_type = NetworkTopologyType.ISOLATED_SEGMENTS
            strahler_status = StrahlerStatus.VALID_COMPUTED
        else:
            topo_type = NetworkTopologyType.DENDRITIC_DAG
            strahler_status = StrahlerStatus.VALID_COMPUTED

        # 7. Compute Strahler stream order ONLY if valid and supported
        strahler_orders: Dict[str, int] = {}
        max_order: Optional[int] = None

        if strahler_status == StrahlerStatus.VALID_COMPUTED:
            strahler_orders = self._compute_strahler_orders(
                segments=segments,
                visited_in_order=visited_in_order,
                node_incoming_ways=node_incoming_ways,
            )
            if strahler_orders:
                max_order = max(strahler_orders.values())
                comp_reasons.append(f"STRAHLER_ORDER_COMPUTED_MAX_{max_order}")

        return ConnectedComponent(
            component_id=component_id,
            segment_ids=seg_ids,
            node_ids=tuple(sorted(all_nodes)),
            topology_type=topo_type,
            is_cyclic=is_cyclic,
            is_bifurcated=is_bifurcated,
            is_truncated=is_truncated,
            has_missing_nodes=False,
            strahler_status=strahler_status,
            strahler_orders=strahler_orders,
            max_strahler_order=max_order,
            junctions=junctions,
            names_in_component=tuple(sorted(names)),
            reason_codes=tuple(comp_reasons),
        )

    def _compute_strahler_orders(
        self,
        segments: Sequence[WaterwaySegment],
        visited_in_order: List[str],
        node_incoming_ways: Dict[int, List[str]],
    ) -> Dict[str, int]:
        """Compute Strahler order for each segment along a validated topological sequence."""
        seg_by_id = {s.id: s for s in segments}
        strahler_orders: Dict[str, int] = {}

        # Process ways in topological order (upstream to downstream)
        for sid in visited_in_order:
            s = seg_by_id.get(sid)
            if not s or s.start_node is None:
                continue

            # Check incoming ways to the start node of this segment
            incoming_to_start = [
                in_id for in_id in node_incoming_ways[s.start_node] if in_id in strahler_orders
            ]

            if not incoming_to_start:
                # Headwater stream with no upstream tributaries
                strahler_orders[sid] = 1
            elif len(incoming_to_start) == 1:
                # Continuation seam without confluence: preserves upstream order
                strahler_orders[sid] = strahler_orders[incoming_to_start[0]]
            else:
                # Confluence of 2 or more tributaries
                in_orders = [strahler_orders[in_id] for in_id in incoming_to_start]
                m = max(in_orders)
                max_count = in_orders.count(m)

                if max_count >= 2:
                    strahler_orders[sid] = m + 1
                else:
                    strahler_orders[sid] = m

        return strahler_orders
