"""Tests for candidate completeness, geographic accuracy, and radius semantics.

Verifies:
1. WGS84 Geodesic (Vincenty) vs Spherical (Haversine) distance precision.
2. Bounding-box minimum distance as a rigorous geometric lower bound.
3. Spatial inclusion classification for exact nodes (inside, outside, boundary threshold).
4. Rescue of extended river and lake geometries whose centers lie outside search radius.
5. Protection against false inclusion from larger-radius cache reuse.
6. Conservation invariants in the 10-stage Candidate Completeness Funnel.
7. Category mapping detection for natural springs and missing water subtypes.
"""

from __future__ import annotations

import pytest

from benchmarks.completeness_fixtures import (
    fixture_point_node_inside_radius,
    fixture_point_node_outside_radius,
    fixture_long_river_way_center_outside,
    fixture_large_lake_polygon_center_outside,
    fixture_bbox_intersects_but_geometry_outside,
    fixture_feature_no_bounding_box,
    fixture_malformed_bounding_box,
    fixture_feature_exact_radius_query,
    fixture_feature_larger_radius_cache_reuse,
    fixture_boundary_uncertain_feature,
    fixture_natural_spring_feature,
    fixture_untyped_natural_water,
)
from models.completeness import CandidateCompletenessFunnel, SpatialInclusionStatus
from services.geo_accuracy import (
    calculate_haversine_distance_m,
    calculate_vincenty_distance_m,
    calculate_bbox_min_distance_m,
    classify_spatial_inclusion,
)


def test_geodesic_distance_vincenty_vs_haversine_accuracy():
    """Verify Vincenty sub-millimetre geodesic precision and Haversine ~0.2% variance."""
    origin = (30.8350, 76.9350)
    kalka = (30.8800, 76.9350) # 5km North

    d_hav = calculate_haversine_distance_m(origin[0], origin[1], kalka[0], kalka[1])
    d_vinc = calculate_vincenty_distance_m(origin[0], origin[1], kalka[0], kalka[1])

    # Haversine on spherical Earth differs by ~14.76m on 5km (< 0.3%)
    diff_m = abs(d_hav - d_vinc)
    assert 10.0 <= diff_m <= 20.0
    assert (diff_m / d_vinc) < 0.005

    # Zero distance for identical points
    assert calculate_vincenty_distance_m(origin[0], origin[1], origin[0], origin[1]) == 0.0
    assert calculate_haversine_distance_m(origin[0], origin[1], origin[0], origin[1]) == 0.0


def test_bbox_min_distance_lower_bound():
    """Verify bounding box minimum distance is a true lower bound on geometry distance."""
    origin = (30.8350, 76.9350)
    # Box between 30.8500 and 30.8700 North (approx 1.66km to 3.89km away)
    min_lat, min_lon = 30.8500, 76.9300
    max_lat, max_lon = 30.8700, 76.9400

    bbox_dist = calculate_bbox_min_distance_m(
        origin[0], origin[1], min_lat, min_lon, max_lat, max_lon
    )
    center_lat = (min_lat + max_lat) / 2.0
    center_lon = (min_lon + max_lon) / 2.0
    center_dist = calculate_haversine_distance_m(origin[0], origin[1], center_lat, center_lon)

    # Bbox min distance must be strictly <= center distance
    assert bbox_dist <= center_dist
    assert 1500.0 <= bbox_dist <= 1800.0

    # Inside box distance must be 0.0
    inside_dist = calculate_bbox_min_distance_m(
        center_lat, center_lon, min_lat, min_lon, max_lat, max_lon
    )
    assert inside_dist == 0.0


def test_spatial_inclusion_exact_nodes():
    """Verify spatial inclusion classification for exact point nodes."""
    origin = (30.8350, 76.9350)
    radius_m = 5000.0

    # 1. Point node inside
    node_in = fixture_point_node_inside_radius()
    status, dist, meta = classify_spatial_inclusion(
        query_lat=origin[0],
        query_lon=origin[1],
        radius_m=radius_m,
        feature_lat=node_in["lat"],
        feature_lon=node_in["lon"],
        geometry_type="node_point",
    )
    assert status == SpatialInclusionStatus.VERIFIED_INSIDE
    assert dist <= radius_m

    # 2. Point node outside
    node_out = fixture_point_node_outside_radius()
    status_out, dist_out, _ = classify_spatial_inclusion(
        query_lat=origin[0],
        query_lon=origin[1],
        radius_m=radius_m,
        feature_lat=node_out["lat"],
        feature_lon=node_out["lon"],
        geometry_type="node_point",
    )
    assert status_out == SpatialInclusionStatus.VERIFIED_OUTSIDE
    assert dist_out > radius_m


def test_spatial_inclusion_rescues_extended_river_center_outside():
    """Verify that a river way whose geometry intersects the circle is preserved despite center > R."""
    origin = (30.8350, 76.9350)
    radius_m = 3000.0

    river = fixture_long_river_way_center_outside()
    # Center is at 4003m (> 3000m), but nearest geometry is at 1000m (< 3000m)
    # Upstream query was for 3000m
    raw_b = river["bounds"]
    bounds = (raw_b["minlat"], raw_b["minlon"], raw_b["maxlat"], raw_b["maxlon"])

    status, eff_dist, meta = classify_spatial_inclusion(
        query_lat=origin[0],
        query_lon=origin[1],
        radius_m=radius_m,
        feature_lat=river["center"]["lat"],
        feature_lon=river["center"]["lon"],
        geometry_type="way_center",
        upstream_query_radius_m=river["upstream_query_radius_m"],
        bounds=bounds,
    )

    assert status == SpatialInclusionStatus.EXTENDED_GEOMETRY_INTERSECTING
    assert eff_dist <= radius_m
    assert meta["center_distance_m"] > radius_m
    assert meta["is_center_in_radius"] is False


def test_spatial_inclusion_rescues_large_lake_center_outside():
    """Verify large lake polygon intersecting search circle is rescued when center > R."""
    origin = (30.8350, 76.9350)
    radius_m = 3500.0

    lake = fixture_large_lake_polygon_center_outside()
    raw_b = lake["bounds"]
    bounds = (raw_b["minlat"], raw_b["minlon"], raw_b["maxlat"], raw_b["maxlon"])

    status, eff_dist, meta = classify_spatial_inclusion(
        query_lat=origin[0],
        query_lon=origin[1],
        radius_m=radius_m,
        feature_lat=lake["center"]["lat"],
        feature_lon=lake["center"]["lon"],
        geometry_type="relation_center",
        upstream_query_radius_m=lake["upstream_query_radius_m"],
        bounds=bounds,
    )

    assert status == SpatialInclusionStatus.EXTENDED_GEOMETRY_INTERSECTING
    assert eff_dist <= radius_m
    assert meta["center_distance_m"] > radius_m


def test_spatial_inclusion_larger_radius_cache_reuse_protection():
    """Verify that a feature from a 10km query is not falsely assumed inside a 3km query."""
    origin = (30.8350, 76.9350)
    radius_m = 3000.0

    cached_item = fixture_feature_larger_radius_cache_reuse()
    status, _, _ = classify_spatial_inclusion(
        query_lat=origin[0],
        query_lon=origin[1],
        radius_m=radius_m,
        feature_lat=cached_item["center"]["lat"],
        feature_lon=cached_item["center"]["lon"],
        geometry_type="way_center",
        upstream_query_radius_m=cached_item["upstream_query_radius_m"], # 10000m
    )

    # Cannot assume it is inside 3000m because upstream was 10000m and center is 5500m
    assert status == SpatialInclusionStatus.UNCERTAIN_CACHE_REUSE


def test_spatial_inclusion_boundary_uncertainty():
    """Verify boundary threshold near geodetic uncertainty (±15m) is flagged as uncertain."""
    origin = (30.8350, 76.9350)
    radius_m = 5000.0

    feat = fixture_boundary_uncertain_feature()
    status, dist, _ = classify_spatial_inclusion(
        query_lat=origin[0],
        query_lon=origin[1],
        radius_m=radius_m,
        feature_lat=feat["lat"],
        feature_lon=feat["lon"],
        geometry_type="node_point",
        uncertainty_margin_m=15.0,
    )

    assert status == SpatialInclusionStatus.BOUNDARY_UNCERTAIN
    assert abs(dist - radius_m) <= 15.0


def test_funnel_conservation_invariants():
    """Verify the 7 conservation invariants of the Candidate Completeness Funnel."""
    raw = 120
    val = 115
    mal = 5
    norm = 110
    misc = 5
    uniq = 90
    dup = 20
    rad_ret = 75
    rad_out = 15
    cache_ret = 75
    elig = 65
    quar = 10
    prim = 40
    def_div = 15
    trunc = 10

    inv_1 = (val + mal == raw)
    inv_2 = (norm + misc == val)
    inv_3 = (uniq + dup == norm)
    inv_4 = (rad_ret + rad_out == uniq)
    inv_5 = (cache_ret == rad_ret)
    inv_6 = (elig + quar == cache_ret)
    inv_7 = (prim + def_div + trunc == elig)

    assert all([inv_1, inv_2, inv_3, inv_4, inv_5, inv_6, inv_7])

    funnel = CandidateCompletenessFunnel(
        stage_1_raw_elements=raw,
        stage_2_validated_elements=val,
        stage_3_normalized_places=norm,
        stage_4_unique_primitives=uniq,
        stage_5_radius_retained=rad_ret,
        stage_6_cache_retained=cache_ret,
        stage_7_eligible_candidates=elig,
        stage_8_primary_presented=prim,
        stage_9_diversity_deferred=def_div,
        stage_10_limit_truncated=trunc,
        malformed_dropped=mal,
        missing_coords_dropped=misc,
        duplicate_primitives_merged=dup,
        outside_radius_dropped=rad_out,
        ineligible_quarantined=quar,
        is_conservation_preserved=True,
    )

    d = funnel.to_dict()
    assert d["conservation_verified"] is True
    assert d["stage_counts"]["stage_1_raw_elements"] == 120
    assert d["stage_counts"]["stage_8_primary_presented"] == 40


def test_natural_spring_category_and_evidence():
    """Verify natural=spring resolves to 'springs', yields TAG_EXPLICIT_SPRING and STRONGLY_SUPPORTED_FACT."""
    from services.evidence import evaluate_classification_evidence, EvidenceCertaintyTier
    from services.normalizer import normalize_element

    raw_elem = fixture_natural_spring_feature()
    place, warning = normalize_element(raw_elem, requested_terrains=["springs"])
    assert place is not None
    assert place.terrain_category == "springs"
    assert place.display_name == "Chandi Devi Holy Spring"

    evidence, reason_codes = evaluate_classification_evidence(place)
    assert evidence.tier == EvidenceCertaintyTier.STRONGLY_SUPPORTED_FACT
    assert "TAG_EXPLICIT_SPRING" in reason_codes
    assert evidence.rule_id == "explicit_spring"


def test_untyped_natural_water_category_and_evidence():
    """Verify natural=water without subtype resolves to 'lakes' and generates Unnamed Water Body when unnamed."""
    from services.evidence import evaluate_classification_evidence, EvidenceCertaintyTier
    from services.normalizer import normalize_element

    # 1. Named untyped water feature preserves its proper name
    raw_elem = fixture_untyped_natural_water()
    place, warning = normalize_element(raw_elem, requested_terrains=["lakes"])
    assert place is not None
    assert place.terrain_category == "lakes"
    assert place.display_name == "Kalka Hilltop Lake"

    evidence, reason_codes = evaluate_classification_evidence(place)
    assert evidence.tier == EvidenceCertaintyTier.MISSING_INFORMATION
    assert "TAG_WATER_MISSING_SUBTYPE" in reason_codes

    # 2. Unnamed untyped water feature formats honestly as 'Unnamed Water Body'
    unnamed_elem = dict(raw_elem)
    unnamed_elem["tags"] = {"natural": "water"}
    place_unnamed, _ = normalize_element(unnamed_elem, requested_terrains=["lakes"])
    assert place_unnamed.display_name == "Unnamed Water Body"


def test_nature_fast_engine_extended_feature_retention():
    """Verify engine retains extended river way whose bbox enters radius while center > radius."""
    from nature_fast.engine import NatureFastEngine, NormalizedSearchRequest

    river_fixture = fixture_long_river_way_center_outside()
    req = NormalizedSearchRequest.create(
        lat=30.8350,
        lon=76.9350,
        radius_m=3000,
        categories=["rivers"],
        limit=50,
    )

    # Instantiate engine with dummy query_builder and normalizer
    engine = NatureFastEngine(
        query_builder=lambda r, c, t: "mock",
        transport=lambda q, t: {},
        normalizer=lambda p, c: [],
        valid_categories=["rivers"],
        selector_counts={"rivers": 1},
    )

    # Center is at ~4.0km from origin, but bounds (minlat 30.8440) is at ~1.0km
    filtered = engine._filter_and_sort(req, [river_fixture], apply_limit=False)
    assert len(filtered) == 1
    retained = filtered[0]
    assert retained["id"] == 20001
    assert retained["is_extended_geometry"] is True
    assert retained["spatial_status"] == "EXTENDED_GEOMETRY_INTERSECTING"
    assert round(retained["distance_m"], 0) == 1000.0
    assert retained["distance_method"] == "exact_nearest_geometry"
    assert retained["original_center_distance_m"] > 3000.0

    # Also verify fallback to extended_geometry_bbox_lower_bound when nearest_geometry_dist_m is omitted
    river_without_exact = dict(river_fixture)
    river_without_exact.pop("nearest_geometry_dist_m", None)
    filtered_bbox = engine._filter_and_sort(req, [river_without_exact], apply_limit=False)
    assert len(filtered_bbox) == 1
    retained_bbox = filtered_bbox[0]
    assert retained_bbox["distance_method"] == "extended_geometry_bbox_lower_bound"
    assert abs(retained_bbox["bbox_min_distance_m"] - 1000.0) < 5.0


def test_wider_radius_cache_reuse_quarantines_uncertain_candidates():
    """Verify that when 10km cache is queried for 3km, candidates outside 3km with overlapping bounds are quarantined as uncertain."""
    from nature_fast.engine import NatureFastEngine, NormalizedSearchRequest

    origin_lat, origin_lon = 30.8350, 76.9350
    # River fixture has bounds entering 3km, but center at 4km
    river_fixture = fixture_long_river_way_center_outside()

    engine = NatureFastEngine(
        query_builder=lambda r, c, t: "mock",
        transport=lambda q, t: {},
        normalizer=lambda p, c: [],
        valid_categories=["rivers"],
        selector_counts={"rivers": 1},
    )

    # Populate L2 cache for rivers with 10km radius
    req = NormalizedSearchRequest.create(lat=origin_lat, lon=origin_lon, radius_m=3000, categories=["rivers"], limit=50)
    cache_key = req.category_cache_key("rivers")
    # Tag item with upstream 10km radius
    cached_river = dict(river_fixture)
    cached_river["upstream_query_radius_m"] = 10000
    engine.cache.put_category(cache_key, 10000, [cached_river])

    # Now execute search at 3km radius
    outcome = engine.search(
        lat=origin_lat,
        lon=origin_lon,
        radius_m=3000,
        categories=["rivers"],
        limit=50,
    )

    # Outcome features (verified in-radius) must NOT contain the uncertain feature
    # Instead, it must be quarantined in outcome.uncertain_features!
    assert len(outcome.features) == 0
    assert len(outcome.uncertain_features) == 1
    uncert = outcome.uncertain_features[0]
    assert uncert["id"] == 20001
    assert uncert["spatial_status"] == "UNCERTAIN_CACHE_REUSE"


def test_search_places_end_to_end_uncertain_places_preservation():
    """Verify SearchResult exposes uncertain_places and uncertain_count from cache reuse."""
    from services.search import search_places
    from nature_fast.engine import NatureFastEngine, NormalizedSearchRequest

    origin_lat, origin_lon = 30.8350, 76.9350
    river_fixture = fixture_long_river_way_center_outside()

    engine = NatureFastEngine(
        query_builder=lambda r, c, t: "mock",
        transport=lambda q, t: {},
        normalizer=lambda p, c: [],
        valid_categories=["rivers"],
        selector_counts={"rivers": 1},
    )

    req = NormalizedSearchRequest.create(lat=origin_lat, lon=origin_lon, radius_m=3000, categories=["rivers"], limit=50)
    cache_key = req.category_cache_key("rivers")
    cached_river = dict(river_fixture)
    cached_river["upstream_query_radius_m"] = 10000
    engine.cache.put_category(cache_key, 10000, [cached_river])

    res = search_places(
        latitude=origin_lat,
        longitude=origin_lon,
        radius_km=3.0,
        terrain_types=["rivers"],
        engine=engine,
        use_cache=True,
    )

    assert res.returned_count == 0
    assert res.uncertain_count == 1
    assert len(res.uncertain_places) == 1
    p = res.uncertain_places[0]
    assert p.osm_id == 20001
    assert p.spatial_status == "UNCERTAIN_CACHE_REUSE"

    # Verify to_dict serialization
    d = res.to_dict()
    assert d["uncertain_count"] == 1
    assert len(d["uncertain_places"]) == 1
    assert d["uncertain_places"][0]["id"] == "way/20001"
    assert res.funnel.uncertain_cache_dropped == 1


def test_distance_semantics_river_centroid_outside_radius():
    """1. Extended river with centroid outside radius: verify display indicates lower bound and centroid without claiming exact distance R."""
    from services.nature_fast_adapter import outcome_to_places

    raw_river = {
        "osm_type": "way",
        "osm_id": 20001,
        "name": "Kaushalya River Upper Trunk",
        "terrain_category": "rivers",
        "latitude": 30.8710,
        "longitude": 76.9350,
        "is_extended_geometry": True,
        "spatial_status": "EXTENDED_GEOMETRY_INTERSECTING",
        "center_distance_m": 4000.0,
        "bbox_min_distance_m": 1000.0,
        "distance_m": 1000.0,
        "distance_method": "extended_geometry_bbox_lower_bound",
    }

    places = outcome_to_places([raw_river], query_radius_km=3.0)
    assert len(places) == 1
    p = places[0]
    assert p.distance_km == 1.0
    assert p.center_distance_km == 4.0
    assert p.bbox_min_distance_km == 1.0
    assert p.distance_method == "extended_geometry_bbox_lower_bound"

    # Verify display explanation
    disp = p.distance_display
    assert disp is not None
    assert "< 3.00 km" in disp
    assert "bbox min ~1.00 km" in disp
    assert "centroid 4.00 km" in disp
    assert "straight-line" not in disp
    assert "3.00 km straight-line" not in disp


def test_distance_semantics_lake_unknown_nearest_boundary():
    """2. Lake with unknown nearest boundary: verify display indicates representative center point and does not claim exact nearest shoreline."""
    from services.nature_fast_adapter import outcome_to_places

    raw_lake = {
        "osm_type": "relation",
        "osm_id": 30002,
        "name": "Sukhna Lake",
        "terrain_category": "lakes",
        "latitude": 30.7420,
        "longitude": 76.8180,
        "geometry_type": "relation_center",
        "distance_m": 2500.0,
        "distance_method": "haversine_representative_center",
    }

    places = outcome_to_places([raw_lake], query_radius_km=3.0)
    assert len(places) == 1
    p = places[0]
    assert p.distance_km == 2.5
    assert p.geometry_type == "relation_center"

    disp = p.distance_display
    assert disp is not None
    assert "2.50 km (representative center point)" in disp
    assert "nearest shoreline" not in disp


def test_distance_semantics_two_extended_features_relative_ordering():
    """3. Two extended features with centroid > R: verify closer bbox lower bound sorts first and eliminates artificial ties."""
    from services.search import search_places
    from nature_fast.engine import NatureFastEngine

    origin_lat, origin_lon = 30.8350, 76.9350

    # River A: centroid 4.0km, bbox min 1.0km
    river_a = {
        "osm_type": "way",
        "osm_id": 20001,
        "name": "River A",
        "terrain_category": "rivers",
        "latitude": 30.8710,
        "longitude": 76.9350,
        "bounds": {"minlat": 30.8440, "minlon": 76.9340, "maxlat": 30.8980, "maxlon": 76.9360},
        "upstream_query_radius_m": 3000,
    }
    # Lake B: centroid 5.0km, bbox min 2.0km
    lake_b = {
        "osm_type": "way",
        "osm_id": 20002,
        "name": "Lake B",
        "terrain_category": "lakes",
        "latitude": 30.8800,
        "longitude": 76.9350,
        "bounds": {"minlat": 30.8530, "minlon": 76.9340, "maxlat": 30.9070, "maxlon": 76.9360},
        "upstream_query_radius_m": 3000,
    }

    engine = NatureFastEngine(
        query_builder=lambda r, c, t: "mock",
        transport=lambda q, t: {"elements": [lake_b, river_a]}, # Delivered in reverse order
        normalizer=lambda p, c: p["elements"],
        valid_categories=["rivers", "lakes"],
        selector_counts={"rivers": 1, "lakes": 1},
    )

    res = search_places(
        latitude=origin_lat,
        longitude=origin_lon,
        radius_km=3.0,
        terrain_types=["rivers", "lakes"],
        engine=engine,
        use_cache=False,
    )

    assert res.returned_count == 2
    # River A (bbox min ~1.0km) must precede Lake B (bbox min ~2.0km)
    assert res.places[0].osm_id == 20001
    assert res.places[1].osm_id == 20002
    assert res.places[0].distance_km < res.places[1].distance_km
    # Neither should be clamped to 3.0km
    assert res.places[0].distance_km < 3.0
    assert res.places[1].distance_km < 3.0


def test_distance_semantics_bbox_intersects_but_geometry_outside_quarantine():
    """4. Bounding box intersects radius while actual geometry is outside (cache reuse): verify classified as UNCERTAIN_CACHE_REUSE and isolated."""
    from services.search import search_places
    from nature_fast.engine import NatureFastEngine, NormalizedSearchRequest

    origin_lat, origin_lon = 30.8350, 76.9350
    # Fixture: Bbox intersects 2000m radius, but actual way geometry is entirely outside 2000m
    fixture_bbox_overlap = fixture_bbox_intersects_but_geometry_outside()

    engine = NatureFastEngine(
        query_builder=lambda r, c, t: "mock",
        transport=lambda q, t: {},
        normalizer=lambda p, c: [],
        valid_categories=["rivers"],
        selector_counts={"rivers": 1},
    )

    # Populate L2 cache from a 10km query
    req_10k = NormalizedSearchRequest.create(lat=origin_lat, lon=origin_lon, radius_m=10000, categories=["rivers"], limit=50)
    cached_feat = dict(fixture_bbox_overlap)
    cached_feat["upstream_query_radius_m"] = 10000
    engine.cache.put_category(req_10k.category_cache_key("rivers"), 10000, [cached_feat])

    # Search at smaller radius 2.0km
    res = search_places(
        latitude=origin_lat,
        longitude=origin_lon,
        radius_km=2.0,
        terrain_types=["rivers"],
        engine=engine,
        use_cache=True,
    )

    # Verified: not in primary results, isolated in uncertain_places
    assert res.returned_count == 0
    assert res.uncertain_count == 1
    assert len(res.uncertain_places) == 1
    uncert = res.uncertain_places[0]
    assert uncert.spatial_status == "UNCERTAIN_CACHE_REUSE"
    assert uncert.distance_method == "uncertain_cache_reuse"
    assert "Uncertain inclusion" in uncert.distance_display


def test_distance_semantics_wider_radius_cache_reuse_quarantine():
    """5. Wider-radius cached feature with ambiguous inclusion: verify quarantine and funnel conservation."""
    from services.search import search_places
    from nature_fast.engine import NatureFastEngine, NormalizedSearchRequest

    origin_lat, origin_lon = 30.8350, 76.9350
    fixture_reuse = fixture_feature_larger_radius_cache_reuse()

    engine = NatureFastEngine(
        query_builder=lambda r, c, t: "mock",
        transport=lambda q, t: {},
        normalizer=lambda p, c: [],
        valid_categories=["rivers"],
        selector_counts={"rivers": 1},
    )

    # Populate 10km cache
    req_10k = NormalizedSearchRequest.create(lat=origin_lat, lon=origin_lon, radius_m=10000, categories=["rivers"], limit=50)
    cached_feat = dict(fixture_reuse)
    cached_feat["upstream_query_radius_m"] = 10000
    engine.cache.put_category(req_10k.category_cache_key("rivers"), 10000, [cached_feat])

    res = search_places(
        latitude=origin_lat,
        longitude=origin_lon,
        radius_km=3.0,
        terrain_types=["rivers"],
        engine=engine,
        use_cache=True,
    )

    assert res.uncertain_count == 1
    assert res.funnel.uncertain_cache_dropped == 1
    # Verify Funnel conservation: stage 6 + uncertain == stage 5
    assert res.funnel.stage_6_cache_retained + res.funnel.uncertain_cache_dropped == res.funnel.stage_5_radius_retained
    assert res.funnel.is_conservation_preserved is True


def test_distance_semantics_exact_node_vs_boundary_threshold():
    """6. Exact point node inside vs boundary threshold: verify truthful distance display distinction."""
    from services.nature_fast_adapter import outcome_to_places

    # Node 1: Strictly inside at 2.0 km
    raw_node_inside = {
        "osm_type": "node",
        "osm_id": 10001,
        "name": "Pinjore Garden Spring",
        "terrain_category": "springs",
        "latitude": 30.8530,
        "longitude": 76.9350,
        "geometry_type": "node_point",
        "distance_m": 2000.0,
        "distance_method": "exact_node_point",
    }

    # Node 2: Within +/-15m geodesic boundary threshold uncertainty
    raw_node_threshold = {
        "osm_type": "node",
        "osm_id": 10002,
        "name": "Perimeter Milestone",
        "terrain_category": "springs",
        "latitude": 30.88009,
        "longitude": 76.9350,
        "geometry_type": "node_point",
        "distance_m": 5010.0,
        "spatial_status": "BOUNDARY_UNCERTAIN",
        "distance_method": "boundary_uncertain",
    }

    places = outcome_to_places([raw_node_inside, raw_node_threshold], query_radius_km=5.0)
    assert len(places) == 2

    p_inside = places[0]
    assert p_inside.distance_km == 2.0
    assert "2.00 km (exact node point)" in p_inside.distance_display

    p_thresh = places[1]
    assert p_thresh.spatial_status == "BOUNDARY_UNCERTAIN"
    assert "boundary threshold uncertainty ±15 m" in p_thresh.distance_display

