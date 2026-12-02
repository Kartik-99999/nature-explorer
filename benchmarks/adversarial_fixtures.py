"""Adversarial Synthetic OSM Fixtures for Nature Explorer Identity Resolution.

Contains >= 120 synthetic OSM elements spanning 14 adversarial topologies:
1. Consecutive ways sharing endpoint node IDs.
2. Named segments separated by a short unmapped gap.
3. Parallel unnamed waterways with overlapping bounding boxes.
4. Parallel waterways with identical names but separate topology.
5. A canal crossing a river without sharing network identity.
6. Branching and braided waterways.
7. Streams with generic names ("Nullah", "Canal", "Drain", "Choe").
8. Woodland polygons with shared borders, roads, and multipolygons.
9. Separate lakes with identical names.
10. Peak nodes and area representations.
11. Relation/member duplicates.
12. Missing endpoint IDs, malformed bounding boxes, corrupt elements.
13. Features truncated at the query boundary.
14. Diverse additional biomes (wetlands, waterfalls, nature reserves, springs).
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


def generate_adversarial_dataset() -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Generates >= 120 synthetic elements and an independent ground-truth cluster mapping.

    Returns:
        (raw_elements, ground_truth_clusters)
        where ground_truth_clusters maps 'type/id' -> 'ground_truth_cluster_id'.
    """
    elements: List[Dict[str, Any]] = []
    ground_truth: Dict[str, str] = {}

    # Center reference: (30.7333, 76.7794)

    # -------------------------------------------------------------------------
    # 1. Consecutive ways sharing endpoint node IDs (15 segments of Ghaggar River)
    # True Cluster: cluster_ghaggar_main
    # -------------------------------------------------------------------------
    base_lat = 30.7500
    base_lon = 76.8000
    for i in range(15):
        w_id = 1000 + i
        n_start = 10000 + i
        n_end = 10000 + i + 1
        lat1 = base_lat + i * 0.0030
        lon1 = base_lon + i * 0.0025
        lat2 = lat1 + 0.0030
        lon2 = lon1 + 0.0025
        elem = {
            "type": "way",
            "id": w_id,
            "center": {"lat": round((lat1 + lat2) / 2.0, 6), "lon": round((lon1 + lon2) / 2.0, 6)},
            "bounds": {
                "minlat": round(min(lat1, lat2), 6),
                "minlon": round(min(lon1, lon2), 6),
                "maxlat": round(max(lat1, lat2), 6),
                "maxlon": round(max(lon1, lon2), 6),
            },
            "nodes": [n_start, 20000 + i, n_end],
            "tags": {
                "waterway": "river",
                "name": "Ghaggar River",
                "natural": "water",
            },
        }
        elements.append(elem)
        ground_truth[f"way/{w_id}"] = "cluster_ghaggar_main"

    # -------------------------------------------------------------------------
    # 2. Named segments separated by a short unmapped gap (Kaushalya River, 4 ways)
    # Bridge/culvert gap ~35m between way 2 and 3. Nodes do not match across gap.
    # True Cluster: cluster_kaushalya_river
    # -------------------------------------------------------------------------
    k_lat = 30.8400
    k_lon = 76.9200
    for i in range(4):
        w_id = 1100 + i
        gap = 0.00035 if i == 2 else 0.0  # ~35m unmapped bridge gap
        lat1 = k_lat + i * 0.0020 + gap
        lon1 = k_lon + i * 0.0018 + gap
        lat2 = lat1 + 0.0020
        lon2 = lon1 + 0.0018
        elem = {
            "type": "way",
            "id": w_id,
            "center": {"lat": round((lat1 + lat2) / 2.0, 6), "lon": round((lon1 + lon2) / 2.0, 6)},
            "bounds": {
                "minlat": round(min(lat1, lat2), 6),
                "minlon": round(min(lon1, lon2), 6),
                "maxlat": round(max(lat1, lat2), 6),
                "maxlon": round(max(lon1, lon2), 6),
            },
            "nodes": [30000 + i * 2, 30000 + i * 2 + 1],
            "tags": {
                "waterway": "river",
                "name": "Kaushalya River",
            },
        }
        elements.append(elem)
        ground_truth[f"way/{w_id}"] = "cluster_kaushalya_river"

    # -------------------------------------------------------------------------
    # 3. Parallel unnamed waterways with overlapping bounding boxes
    # Two distinct drainage gullies running parallel 50m apart (East vs West)
    # True Clusters: cluster_unnamed_parallel_west (2 ways), cluster_unnamed_parallel_east (2 ways)
    # -------------------------------------------------------------------------
    for i in range(2):
        # West gully
        w_id_w = 1200 + i
        lat1_w = 30.7100 + i * 0.0025
        lon1_w = 76.8500 + i * 0.0005
        lat2_w = lat1_w + 0.0025
        lon2_w = lon1_w + 0.0005
        elements.append({
            "type": "way",
            "id": w_id_w,
            "center": {"lat": round((lat1_w + lat2_w) / 2.0, 6), "lon": round((lon1_w + lon2_w) / 2.0, 6)},
            "bounds": {
                "minlat": round(min(lat1_w, lat2_w), 6),
                "minlon": round(min(lon1_w, lon2_w) - 0.0004, 6),  # bounding box widens slightly
                "maxlat": round(max(lat1_w, lat2_w), 6),
                "maxlon": round(max(lon1_w, lon2_w) + 0.0004, 6),
            },
            "nodes": [40000 + i, 40000 + i + 1],
            "tags": {"waterway": "stream"},
        })
        ground_truth[f"way/{w_id_w}"] = "cluster_unnamed_parallel_west"

        # East gully (50m east: delta lon ~0.0006)
        w_id_e = 1250 + i
        lat1_e = 30.7100 + i * 0.0025
        lon1_e = 76.8506 + i * 0.0005
        lat2_e = lat1_e + 0.0025
        lon2_e = lon1_e + 0.0005
        elements.append({
            "type": "way",
            "id": w_id_e,
            "center": {"lat": round((lat1_e + lat2_e) / 2.0, 6), "lon": round((lon1_e + lon2_e) / 2.0, 6)},
            "bounds": {
                "minlat": round(min(lat1_e, lat2_e), 6),
                "minlon": round(min(lon1_e, lon2_e) - 0.0004, 6),  # overlaps with West bounding box!
                "maxlat": round(max(lat1_e, lat2_e), 6),
                "maxlon": round(max(lon1_e, lon2_e) + 0.0004, 6),
            },
            "nodes": [41000 + i, 41000 + i + 1],
            "tags": {"waterway": "stream"},
        })
        ground_truth[f"way/{w_id_e}"] = "cluster_unnamed_parallel_east"

    # -------------------------------------------------------------------------
    # 4. Parallel waterways with identical names but separate topology
    # Sirhind Canal twin branches (North Channel vs South Channel, 3 segments each)
    # True Clusters: cluster_sirhind_north, cluster_sirhind_south
    # -------------------------------------------------------------------------
    for i in range(3):
        # North channel
        w_id_n = 1300 + i
        lat1 = 30.6500 + i * 0.003
        lon1 = 76.6000 + i * 0.003
        elements.append({
            "type": "way",
            "id": w_id_n,
            "center": {"lat": round(lat1 + 0.0015, 6), "lon": round(lon1 + 0.0015, 6)},
            "bounds": {"minlat": round(lat1, 6), "minlon": round(lon1, 6), "maxlat": round(lat1 + 0.003, 6), "maxlon": round(lon1 + 0.003, 6)},
            "nodes": [50000 + i, 50000 + i + 1],
            "tags": {"waterway": "canal", "name": "Sirhind Canal"},
        })
        ground_truth[f"way/{w_id_n}"] = "cluster_sirhind_north"

        # South channel (120m south)
        w_id_s = 1350 + i
        lat1_s = lat1 - 0.0012
        lon1_s = lon1
        elements.append({
            "type": "way",
            "id": w_id_s,
            "center": {"lat": round(lat1_s + 0.0015, 6), "lon": round(lon1_s + 0.0015, 6)},
            "bounds": {"minlat": round(lat1_s, 6), "minlon": round(lon1_s, 6), "maxlat": round(lat1_s + 0.003, 6), "maxlon": round(lon1_s + 0.003, 6)},
            "nodes": [51000 + i, 51000 + i + 1],
            "tags": {"waterway": "canal", "name": "Sirhind Canal"},
        })
        ground_truth[f"way/{w_id_s}"] = "cluster_sirhind_south"

    # -------------------------------------------------------------------------
    # 5. A canal crossing a river without sharing network identity
    # SYL Canal (2 ways) crossing Sukhna Choe (2 ways) via an aqueduct (intersecting bounds)
    # True Clusters: cluster_syl_canal, cluster_sukhna_choe_crossing
    # -------------------------------------------------------------------------
    # SYL Canal (runs East-West)
    for i in range(2):
        w_id = 1400 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": 30.6800, "lon": round(76.7500 + i * 0.004, 6)},
            "bounds": {"minlat": 30.6795, "minlon": round(76.7480 + i * 0.004, 6), "maxlat": 30.6805, "maxlon": round(76.7520 + i * 0.004, 6)},
            "nodes": [60000 + i, 60000 + i + 1],
            "tags": {"waterway": "canal", "name": "SYL Canal"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_syl_canal"

    # Sukhna Choe (runs North-South directly through same lat/lon intersection)
    for i in range(2):
        w_id = 1450 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.6780 + i * 0.004, 6), "lon": 76.7520},
            "bounds": {"minlat": round(30.6760 + i * 0.004, 6), "minlon": 76.7515, "maxlat": round(30.6800 + i * 0.004, 6), "maxlon": 76.7525},
            "nodes": [61000 + i, 61000 + i + 1],
            "tags": {"waterway": "river", "name": "Sukhna Choe"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_sukhna_choe_crossing"

    # -------------------------------------------------------------------------
    # 6. Branching and braided waterways (8 ways)
    # Main Channel (3 ways), Braided Side Channel (3 ways), Dangri Tributary (2 ways)
    # True Clusters: cluster_braid_main, cluster_braid_side, cluster_tributary_dangri
    # -------------------------------------------------------------------------
    for i in range(3):
        w_id = 1500 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.5000 + i * 0.003, 6), "lon": round(76.9000 + i * 0.002, 6)},
            "bounds": {"minlat": round(30.499 + i * 0.003, 6), "minlon": round(76.899 + i * 0.002, 6), "maxlat": round(30.503 + i * 0.003, 6), "maxlon": round(76.903 + i * 0.002, 6)},
            "nodes": [70000 + i, 70000 + i + 1],
            "tags": {"waterway": "river", "name": "Markanda River"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_braid_main"

    for i in range(3):
        w_id = 1520 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.5000 + i * 0.003, 6), "lon": round(76.9008 + i * 0.002, 6)},
            "bounds": {"minlat": round(30.499 + i * 0.003, 6), "minlon": round(76.8998 + i * 0.002, 6), "maxlat": round(30.503 + i * 0.003, 6), "maxlon": round(76.9038 + i * 0.002, 6)},
            "nodes": [71000 + i, 71000 + i + 1],
            "tags": {"waterway": "river", "name": "Markanda River (Braided Channel)"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_braid_side"

    for i in range(2):
        w_id = 1540 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.5080 + i * 0.002, 6), "lon": round(76.9100 + i * 0.002, 6)},
            "bounds": {"minlat": round(30.507 + i * 0.002, 6), "minlon": round(76.909 + i * 0.002, 6), "maxlat": round(30.511 + i * 0.002, 6), "maxlon": round(76.913 + i * 0.002, 6)},
            "nodes": [72000 + i, 72000 + i + 1],
            "tags": {"waterway": "stream", "name": "Dangri River"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_tributary_dangri"

    # -------------------------------------------------------------------------
    # 7. Streams with generic names (10 ways across 4 distinct streams)
    # Distinct streams in adjacent gullies named "Nullah", "Choe", "Canal", "Drain"
    # True Clusters: cluster_generic_nullah_a (3), cluster_generic_nullah_b (3),
    #                cluster_generic_drain_a (2), cluster_generic_drain_b (2)
    # -------------------------------------------------------------------------
    for i in range(3):
        w_id = 1600 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7800 + i * 0.002, 6), "lon": round(76.8200 + i * 0.001, 6)},
            "bounds": {"minlat": round(30.779 + i * 0.002, 6), "minlon": round(76.819 + i * 0.001, 6), "maxlat": round(30.783 + i * 0.002, 6), "maxlon": round(76.823 + i * 0.001, 6)},
            "nodes": [80000 + i, 80000 + i + 1],
            "tags": {"waterway": "stream", "name": "Nullah"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_generic_nullah_a"

    for i in range(3):
        w_id = 1610 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7800 + i * 0.002, 6), "lon": round(76.8215 + i * 0.001, 6)},
            "bounds": {"minlat": round(30.779 + i * 0.002, 6), "minlon": round(76.8205 + i * 0.001, 6), "maxlat": round(30.783 + i * 0.002, 6), "maxlon": round(76.8245 + i * 0.001, 6)},
            "nodes": [81000 + i, 81000 + i + 1],
            "tags": {"waterway": "stream", "name": "Nullah"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_generic_nullah_b"

    for i in range(2):
        w_id = 1620 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7900 + i * 0.002, 6), "lon": round(76.8300 + i * 0.001, 6)},
            "bounds": {"minlat": round(30.789 + i * 0.002, 6), "minlon": round(76.829 + i * 0.001, 6), "maxlat": round(30.793 + i * 0.002, 6), "maxlon": round(76.833 + i * 0.001, 6)},
            "nodes": [82000 + i, 82000 + i + 1],
            "tags": {"waterway": "drain", "name": "Drain"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_generic_drain_a"

    for i in range(2):
        w_id = 1630 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7900 + i * 0.002, 6), "lon": round(76.8320 + i * 0.001, 6)},
            "bounds": {"minlat": round(30.789 + i * 0.002, 6), "minlon": round(76.831 + i * 0.001, 6), "maxlat": round(30.793 + i * 0.002, 6), "maxlon": round(76.835 + i * 0.001, 6)},
            "nodes": [83000 + i, 83000 + i + 1],
            "tags": {"waterway": "drain", "name": "Drain"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_generic_drain_b"

    # -------------------------------------------------------------------------
    # 8. Woodland polygons: shared borders, road gap, multipolygon (9 elements)
    # - Bir Shikargah: 2 parcels separated by 20m road (cluster_bir_shikargah)
    # - Khol Hi Raitan: 2 parcels adjacent but distinct forest (cluster_khol_hi_raitan)
    # - Morni Reserve Multipolygon: 1 relation + 3 outer ways + 1 inner clearing
    #   (cluster_morni_multipolygon)
    # -------------------------------------------------------------------------
    # Bir Shikargah (2 parcels separated by road)
    for i in range(2):
        w_id = 1700 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.6900 + i * 0.0025, 6), "lon": 76.9300},
            "bounds": {"minlat": round(30.688 + i * 0.0025, 6), "minlon": 76.928, "maxlat": round(30.692 + i * 0.0025, 6), "maxlon": 76.932},
            "nodes": [84000 + i * 4, 84000 + i * 4 + 1, 84000 + i * 4 + 2, 84000 + i * 4],
            "tags": {"landuse": "forest", "name": "Bir Shikargah Wildlife Sanctuary"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_bir_shikargah"

    # Khol Hi Raitan (2 parcels sharing boundary with Bir Shikargah but different name)
    for i in range(2):
        w_id = 1710 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.6950 + i * 0.0025, 6), "lon": 76.9360},
            "bounds": {"minlat": round(30.693 + i * 0.0025, 6), "minlon": 76.934, "maxlat": round(30.697 + i * 0.0025, 6), "maxlon": 76.938},
            "nodes": [85000 + i * 4, 85000 + i * 4 + 1, 85000 + i * 4 + 2, 85000 + i * 4],
            "tags": {"landuse": "forest", "name": "Khol Hi Raitan Wildlife Sanctuary"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_khol_hi_raitan"

    # Morni Reserve multipolygon
    r_id = 9001
    elements.append({
        "type": "relation",
        "id": r_id,
        "center": {"lat": 30.7000, "lon": 77.0100},
        "bounds": {"minlat": 30.6900, "minlon": 77.0000, "maxlat": 30.7100, "maxlon": 77.0200},
        "members": [
            {"type": "way", "ref": 1720, "role": "outer"},
            {"type": "way", "ref": 1721, "role": "outer"},
            {"type": "way", "ref": 1722, "role": "outer"},
            {"type": "way", "ref": 1723, "role": "inner"},
        ],
        "tags": {"type": "multipolygon", "boundary": "protected_area", "name": "Morni Hills Reserve Forest"},
    })
    ground_truth[f"relation/{r_id}"] = "cluster_morni_multipolygon"

    for i in range(3):
        w_id = 1720 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.6950 + i * 0.005, 6), "lon": round(77.0050 + i * 0.005, 6)},
            "bounds": {"minlat": 30.6920, "minlon": 77.0020, "maxlat": 30.7080, "maxlon": 77.0180},
            "nodes": [86000 + i, 86000 + i + 1],
            "tags": {"boundary": "protected_area", "name": "Morni Hills Reserve Forest"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_morni_multipolygon"

    # Inner clearing (lake or settlement) inside multipolygon
    elements.append({
        "type": "way",
        "id": 1723,
        "center": {"lat": 30.7000, "lon": 77.0100},
        "bounds": {"minlat": 30.6980, "minlon": 77.0080, "maxlat": 30.7020, "maxlon": 77.0120},
        "nodes": [86010, 86011, 86012, 86010],
        "tags": {"natural": "water", "name": "Morni Clearing Lake"},
    })
    ground_truth["way/1723"] = "cluster_morni_clearing_lake"  # Distinct physical feature!

    # -------------------------------------------------------------------------
    # 9. Separate lakes with identical names (4 elements across 2 lakes)
    # Check dam North vs Check dam South (both named "Talai", 150m apart)
    # True Clusters: cluster_talai_north (2 ways), cluster_talai_south (2 ways)
    # -------------------------------------------------------------------------
    for i in range(2):
        w_id = 1800 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": 30.8100, "lon": round(76.8800 + i * 0.001, 6)},
            "bounds": {"minlat": 30.8090, "minlon": 76.8795, "maxlat": 30.8110, "maxlon": 76.8815},
            "nodes": [87000 + i, 87000 + i + 1],
            "tags": {"natural": "water", "water": "pond", "name": "Talai"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_talai_north"

    for i in range(2):
        w_id = 1810 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": 30.8120, "lon": round(76.8800 + i * 0.001, 6)},
            "bounds": {"minlat": 30.8115, "minlon": 76.8795, "maxlat": 30.8135, "maxlon": 76.8815},
            "nodes": [87010 + i, 87010 + i + 1],
            "tags": {"natural": "water", "water": "pond", "name": "Talai"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_talai_south"

    # -------------------------------------------------------------------------
    # 10. Peak nodes and duplicate area representations (6 elements)
    # Morni Peak (1 node + 1 area locality representing same peak summit)
    # Tipra Peak (node), Naraingarh Ridge Peak (node), Kalka Hill (node), Pinjore Peak (node)
    # -------------------------------------------------------------------------
    elements.append({
        "type": "node",
        "id": 1901,
        "lat": 30.7000,
        "lon": 77.0800,
        "tags": {"natural": "peak", "name": "Morni Peak", "ele": "1220"},
    })
    ground_truth["node/1901"] = "cluster_peak_morni"

    elements.append({
        "type": "way",
        "id": 1902,
        "center": {"lat": 30.7001, "lon": 77.0801},
        "bounds": {"minlat": 30.6998, "minlon": 77.0798, "maxlat": 30.7004, "maxlon": 77.0804},
        "nodes": [88001, 88002, 88003, 88001],
        "tags": {"place": "locality", "name": "Morni Peak", "natural": "peak"},
    })
    ground_truth["way/1902"] = "cluster_peak_morni"  # Same physical peak entity

    elements.append({
        "type": "node",
        "id": 1903,
        "lat": 30.7050,
        "lon": 77.0850,
        "tags": {"natural": "peak", "name": "Tipra Peak", "ele": "1180"},
    })
    ground_truth["node/1903"] = "cluster_peak_tipra"

    elements.append({
        "type": "node",
        "id": 1904,
        "lat": 30.7200,
        "lon": 77.0900,
        "tags": {"natural": "peak", "name": "Naraingarh Ridge", "ele": "1050"},
    })
    ground_truth["node/1904"] = "cluster_peak_naraingarh"

    elements.append({
        "type": "node",
        "id": 1905,
        "lat": 30.8350,
        "lon": 76.9350,
        "tags": {"natural": "peak", "name": "Kalka Hill", "ele": "670"},
    })
    ground_truth["node/1905"] = "cluster_peak_kalka"

    elements.append({
        "type": "node",
        "id": 1906,
        "lat": 30.8000,
        "lon": 76.9100,
        "tags": {"natural": "peak", "name": "Pinjore Summit", "ele": "620"},
    })
    ground_truth["node/1906"] = "cluster_peak_pinjore"

    # -------------------------------------------------------------------------
    # 11. Relation/member duplicates (4 elements)
    # Waterway relation for Sirsa River + 3 member ways
    # True Cluster: cluster_sirsa_river_relation
    # -------------------------------------------------------------------------
    r_sirsa = 9002
    elements.append({
        "type": "relation",
        "id": r_sirsa,
        "center": {"lat": 30.9500, "lon": 76.7000},
        "bounds": {"minlat": 30.9400, "minlon": 76.6800, "maxlat": 30.9600, "maxlon": 76.7200},
        "members": [
            {"type": "way", "ref": 1921, "role": "main_stream"},
            {"type": "way", "ref": 1922, "role": "main_stream"},
            {"type": "way", "ref": 1923, "role": "main_stream"},
        ],
        "tags": {"type": "waterway", "waterway": "river", "name": "Sirsa River"},
    })
    ground_truth[f"relation/{r_sirsa}"] = "cluster_sirsa_river_relation"

    for i in range(3):
        w_id = 1921 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.9450 + i * 0.005, 6), "lon": round(76.6900 + i * 0.010, 6)},
            "bounds": {"minlat": 30.9400, "minlon": 76.6800, "maxlat": 30.9600, "maxlon": 76.7200},
            "nodes": [89000 + i, 89000 + i + 1],
            "tags": {"waterway": "river", "name": "Sirsa River"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_sirsa_river_relation"

    # -------------------------------------------------------------------------
    # 12. Corrupt / edge-case elements (8 elements)
    # Missing tags, inverted bounds, null coords, empty nodes
    # -------------------------------------------------------------------------
    elements.extend([
        {"type": "way", "id": 9901, "center": {"lat": 30.70, "lon": 76.70}, "nodes": [], "tags": {}},  # No tags
        {"type": "way", "id": 9902, "center": {"lat": 30.71, "lon": 76.71}, "nodes": [991], "tags": {"waterway": "stream", "name": "   "}},  # Whitespace name
        {"type": "node", "id": 9903, "lat": None, "lon": 76.72, "tags": {"natural": "peak", "name": "Null Peak"}},  # Null lat
        {"type": "node", "id": 9904, "lat": 30.73, "lon": float("nan"), "tags": {"natural": "peak", "name": "NaN Peak"}},  # NaN lon
        {"type": "way", "id": 9905, "center": {"lat": 30.74, "lon": 76.74}, "bounds": {"minlat": 30.80, "maxlat": 30.70, "minlon": 76.70, "maxlon": 76.80}, "nodes": [995], "tags": {"waterway": "river", "name": "Inverted River"}},  # Inverted bounds
        {"type": "relation", "id": 9906, "tags": {"type": "multipolygon"}, "members": []},  # Empty relation
        {"type": "way", "id": 9907, "center": {"lat": 30.75, "lon": 76.75}, "tags": {"highway": "primary", "name": "Grand Trunk Road"}},  # Non-nature highway
        {"type": "node", "id": 9908, "lat": 30.76, "lon": 76.76, "tags": {"amenity": "restaurant", "name": "Dhabha"}},  # Amenity
    ])
    for elem_id in [9901, 9902, 9903, 9904, 9905, 9906, 9907, 9908]:
        ground_truth[f"{elements[-8 + (elem_id - 9901)]['type']}/{elem_id}"] = f"corrupt_{elem_id}"

    # -------------------------------------------------------------------------
    # 13. Features truncated at query boundary (8 ways)
    # Boundary river A (4 ways, touching search boundary circle)
    # Boundary river B (4 ways, continuing beyond boundary)
    # -------------------------------------------------------------------------
    for i in range(4):
        w_id = 2000 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.9000 + i * 0.003, 6), "lon": round(76.9900 + i * 0.002, 6)},
            "bounds": {"minlat": round(30.898 + i * 0.003, 6), "minlon": 76.988, "maxlat": round(30.904 + i * 0.003, 6), "maxlon": 76.994},
            "nodes": [90000 + i, 90000 + i + 1],
            "tags": {"waterway": "river", "name": "Boundary River North"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_boundary_river_a"

    for i in range(4):
        w_id = 2050 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.5500 - i * 0.003, 6), "lon": round(76.6500 - i * 0.002, 6)},
            "bounds": {"minlat": round(30.546 - i * 0.003, 6), "minlon": 76.646, "maxlat": round(30.552 - i * 0.003, 6), "maxlon": 76.652},
            "nodes": [91000 + i, 91000 + i + 1],
            "tags": {"waterway": "river", "name": "Boundary River South"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_boundary_river_b"

    # -------------------------------------------------------------------------
    # 14. Additional diverse natural biomes (34 elements to ensure comprehensive coverage)
    # - Sukhna Lake (1 large waterbody way)
    # - Mirzapur Dam Lake (1 way)
    # - Siswan Dam Lake (1 way)
    # - Kaushalya Dam Lake (1 way)
    # - Tikkar Taal Lake (1 way)
    # - Chattror Spring (1 node)
    # - Morni Waterfall (1 node)
    # - Nepli Reserve Forest (5 parcels)
    # - Kansal Reserve Forest (5 parcels)
    # - Jayanti Devi River (6 contiguous ways)
    # - Patiala Ki Rao Choe (8 contiguous ways)
    # - Mansa Devi Wetland (4 area ways)
    # -------------------------------------------------------------------------
    # Standalone lakes
    lakes = [
        (2101, "Sukhna Lake", 30.7420, 76.8180, "cluster_sukhna_lake"),
        (2102, "Mirzapur Dam Lake", 30.8400, 76.7700, "cluster_mirzapur_dam"),
        (2103, "Siswan Dam Lake", 30.8600, 76.7500, "cluster_siswan_dam"),
        (2104, "Kaushalya Dam Lake", 30.8550, 76.9150, "cluster_kaushalya_dam"),
        (2105, "Tikkar Taal Lake", 30.7020, 77.0600, "cluster_tikkar_taal"),
    ]
    for w_id, name, lat, lon, clus in lakes:
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": lat, "lon": lon},
            "bounds": {"minlat": lat - 0.005, "minlon": lon - 0.005, "maxlat": lat + 0.005, "maxlon": lon + 0.005},
            "nodes": [92000 + w_id, 92000 + w_id + 1, 92000 + w_id + 2, 92000 + w_id],
            "tags": {"natural": "water", "water": "lake", "name": name},
        })
        ground_truth[f"way/{w_id}"] = clus

    # Spring and Waterfall
    elements.append({
        "type": "node",
        "id": 2106,
        "lat": 30.7150,
        "lon": 77.0400,
        "tags": {"natural": "spring", "name": "Chattror Natural Spring"},
    })
    ground_truth["node/2106"] = "cluster_chattror_spring"

    elements.append({
        "type": "node",
        "id": 2107,
        "lat": 30.7250,
        "lon": 77.0500,
        "tags": {"waterway": "waterfall", "name": "Morni Waterfall"},
    })
    ground_truth["node/2107"] = "cluster_morni_waterfall"

    # Nepli Reserve Forest (5 parcels)
    for i in range(5):
        w_id = 2200 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7600 + i * 0.003, 6), "lon": round(76.8400 + i * 0.002, 6)},
            "bounds": {"minlat": round(30.758 + i * 0.003, 6), "minlon": 76.838, "maxlat": round(30.764 + i * 0.003, 6), "maxlon": 76.844},
            "nodes": [93000 + i * 4, 93000 + i * 4 + 1, 93000 + i * 4 + 2, 93000 + i * 4],
            "tags": {"landuse": "forest", "name": "Nepli Reserved Forest"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_nepli_forest"

    # Kansal Reserve Forest (5 parcels)
    for i in range(5):
        w_id = 2210 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7700 + i * 0.003, 6), "lon": round(76.8000 + i * 0.002, 6)},
            "bounds": {"minlat": round(30.768 + i * 0.003, 6), "minlon": 76.798, "maxlat": round(30.774 + i * 0.003, 6), "maxlon": 76.804},
            "nodes": [94000 + i * 4, 94000 + i * 4 + 1, 94000 + i * 4 + 2, 94000 + i * 4],
            "tags": {"landuse": "forest", "name": "Kansal Reserved Forest"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_kansal_forest"

    # Jayanti Devi River (6 contiguous segments)
    for i in range(6):
        w_id = 2220 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.8200 + i * 0.0025, 6), "lon": round(76.7800 + i * 0.002, 6)},
            "bounds": {"minlat": round(30.818 + i * 0.0025, 6), "minlon": 76.778, "maxlat": round(30.824 + i * 0.0025, 6), "maxlon": 76.784},
            "nodes": [95000 + i, 95000 + i + 1],
            "tags": {"waterway": "river", "name": "Jayanti Devi River"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_jayanti_devi_river"

    # Patiala Ki Rao Choe (8 contiguous segments)
    for i in range(8):
        w_id = 2230 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7500 + i * 0.003, 6), "lon": round(76.7200 + i * 0.0025, 6)},
            "bounds": {"minlat": round(30.748 + i * 0.003, 6), "minlon": 76.718, "maxlat": round(30.754 + i * 0.003, 6), "maxlon": 76.724},
            "nodes": [96000 + i, 96000 + i + 1],
            "tags": {"waterway": "river", "name": "Patiala Ki Rao Choe"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_patiala_ki_rao"

    # Mansa Devi Wetland (3 wetland area ways)
    for i in range(3):
        w_id = 2240 + i
        elements.append({
            "type": "way",
            "id": w_id,
            "center": {"lat": round(30.7100 + i * 0.0015, 6), "lon": round(76.8600 + i * 0.0015, 6)},
            "bounds": {"minlat": 30.709, "minlon": 76.859, "maxlat": 30.714, "maxlon": 76.864},
            "nodes": [97000 + i * 4, 97000 + i * 4 + 1, 97000 + i * 4 + 2, 97000 + i * 4],
            "tags": {"natural": "wetland", "name": "Mansa Devi Wetland"},
        })
        ground_truth[f"way/{w_id}"] = "cluster_mansa_devi_wetland"

    return elements, ground_truth
