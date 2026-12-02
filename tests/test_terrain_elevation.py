"""Tests for the Topographic Elevation Context & Relative Relief Research Prototype."""

import json
import sqlite3
from pathlib import Path
import pytest

from services.terrain_elevation import (
    TopographicCategory,
    TopographicContext,
    parse_elevation_from_tags,
    evaluate_viewpoint_potential,
    classify_topographic_feature,
    compute_topographic_context,
    batch_evaluate_peaks_topography,
    MIN_TERRESTRIAL_ELEVATION_M,
    MAX_TERRESTRIAL_ELEVATION_M,
)

REAL_DB_PATH = Path("data/osm/indexed/kalka_morni_nature.db")


class TestElevationParsing:
    """Test parsing and normalization of elevation from raw OSM tags."""

    def test_pure_metric_numbers(self):
        val, source = parse_elevation_from_tags({"ele": "1908"})
        assert val == 1908.0
        assert source == "tag_verified_metres"

        val_float, _ = parse_elevation_from_tags({"ele": "2248.5"})
        assert val_float == 2248.5

    def test_metric_suffixes(self):
        val1, s1 = parse_elevation_from_tags({"ele": "1872 m"})
        assert val1 == 1872.0
        assert s1 == "tag_verified_metres"

        val2, _ = parse_elevation_from_tags({"ele": "1872m"})
        assert val2 == 1872.0

        val3, _ = parse_elevation_from_tags({"elevation": "2098 meters"})
        assert val3 == 2098.0

        val4, _ = parse_elevation_from_tags({"alt": "500 metres"})
        assert val4 == 500.0

    def test_imperial_feet_conversion(self):
        # 6260 ft = 1908.048 m -> rounded to 1908.0 m
        val, source = parse_elevation_from_tags({"ele": "6260 ft"})
        assert val == pytest.approx(1908.0, abs=0.1)
        assert source == "tag_converted_feet"

        val2, s2 = parse_elevation_from_tags({"ele": "6260'"})
        assert val2 == pytest.approx(1908.0, abs=0.1)
        assert s2 == "tag_converted_feet"

    def test_invalid_and_out_of_bounds_elevations(self):
        # Malformed text
        val, source = parse_elevation_from_tags({"ele": "very high"})
        assert val is None
        assert source == "unknown"

        # Extreme values out of terrestrial bounds
        val_high, s_high = parse_elevation_from_tags({"ele": "15000"})
        assert val_high is None
        assert s_high == "unknown"

        val_low, s_low = parse_elevation_from_tags({"ele": "-1000"})
        assert val_low is None
        assert s_low == "unknown"

    def test_empty_and_missing_tags(self):
        val, source = parse_elevation_from_tags({})
        assert val is None
        assert source == "unknown"


class TestTopographicClassification:
    """Test classification into scale tiers."""

    def test_major_summit_threshold(self):
        cat = classify_topographic_feature(2248.0, {"natural": "peak"})
        assert cat == TopographicCategory.MAJOR_SUMMIT

    def test_prominent_peak_threshold(self):
        cat = classify_topographic_feature(1898.0, {"natural": "peak"})
        assert cat == TopographicCategory.PROMINENT_PEAK

    def test_foothill_summit_threshold(self):
        cat = classify_topographic_feature(1191.0, {"natural": "peak"})
        assert cat == TopographicCategory.FOOTHILL_SUMMIT

    def test_low_hill_threshold(self):
        cat = classify_topographic_feature(450.0, {"natural": "peak"})
        assert cat == TopographicCategory.LOW_HILL_OR_KNOLL

    def test_ridge_or_cliff_structural_override(self):
        cat_cliff = classify_topographic_feature(None, {"natural": "cliff"})
        assert cat_cliff == TopographicCategory.RIDGE_OR_CLIFF

        cat_ridge = classify_topographic_feature(1500.0, {"natural": "ridge"})
        assert cat_ridge == TopographicCategory.RIDGE_OR_CLIFF

    def test_unclassified_missing_elevation(self):
        cat = classify_topographic_feature(None, {"natural": "peak"})
        assert cat == TopographicCategory.UNCLASSIFIED_ELEVATION


class TestViewpointMiningAndSafety:
    """Test extraction of scenic lookouts and safety disclaimers."""

    def test_tourism_viewpoint_tag(self):
        assert evaluate_viewpoint_potential({"tourism": "viewpoint"}) is True
        assert evaluate_viewpoint_potential({"viewpoint": "yes"}) is True

    def test_name_and_description_viewpoint_cues(self):
        assert evaluate_viewpoint_potential({"name": "Sunset Point Kasauli"}) is True
        assert evaluate_viewpoint_potential({"name": "Monkey Point"}) is True
        assert evaluate_viewpoint_potential({"description": "Popular panoramic look out"}) is True
        assert evaluate_viewpoint_potential({"name": "Regular Pine Woods"}) is False

    def test_safety_advisory_is_present(self):
        ctx = compute_topographic_context(
            feature_lat=30.9,
            feature_lon=76.9,
            tags={"natural": "peak", "ele": "2248"},
        )
        assert "High elevation and steep terrain" in ctx.safety_advisory
        assert "not guarantee safe trails" in ctx.safety_advisory
        assert ctx.to_dict()["safety_advisory"] == ctx.safety_advisory


class TestRealDatabaseTopography:
    """Validate topography calculation against real indexed North India regional database."""

    @pytest.mark.skipif(not REAL_DB_PATH.exists(), reason="Real database not present")
    def test_peaks_elevation_ranking_and_dominance(self):
        conn = sqlite3.connect(REAL_DB_PATH)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT name, latitude, longitude, tags_json FROM places WHERE category = 'hills_peaks' AND primary_type = 'natural=peak'"
        )
        rows = cursor.fetchall()
        conn.close()

        assert len(rows) >= 9

        peak_records = []
        for name, lat, lon, tags_json in rows:
            tags = json.loads(tags_json)
            peak_records.append({
                "name": name,
                "latitude": lat,
                "longitude": lon,
                "tags": tags,
            })

        contexts = batch_evaluate_peaks_topography(peak_records)
        assert len(contexts) == len(peak_records)

        # Pair names with their contexts
        results = list(zip([p["name"] for p in peak_records], contexts))

        # Filter those with known elevations
        elevated = [
            (name, ctx) for name, ctx in results if ctx.elevation_m is not None
        ]
        assert len(elevated) >= 7

        # Find Karol Tibba
        karol_matches = [ctx for name, ctx in elevated if name == "Karol Tibba"]
        assert len(karol_matches) == 1
        karol_ctx = karol_matches[0]
        assert karol_ctx.elevation_m == 2248.0
        assert karol_ctx.topographic_category == TopographicCategory.MAJOR_SUMMIT
        assert karol_ctx.local_relief_ranking == 1  # Highest summit in region
        assert karol_ctx.relative_dominance_m > 0  # Dominates neighbor median

        # Find Kali Tibba
        kali_matches = [ctx for name, ctx in elevated if name == "Kali Tibba"]
        assert len(kali_matches) == 1
        kali_ctx = kali_matches[0]
        assert kali_ctx.elevation_m == 2170.0
        assert kali_ctx.topographic_category == TopographicCategory.MAJOR_SUMMIT
        assert kali_ctx.local_relief_ranking == 2  # Second highest

        # Find Kasauli Peak
        kasauli_matches = [ctx for name, ctx in elevated if name == "Kasauli Peak"]
        assert len(kasauli_matches) == 1
        kasauli_ctx = kasauli_matches[0]
        assert kasauli_ctx.elevation_m == 1908.0
        assert kasauli_ctx.topographic_category == TopographicCategory.PROMINENT_PEAK
        assert kasauli_ctx.local_relief_ranking > 2


class TestTopographicPresentationFormatting:
    """Validate card presentation formatting and data integrity."""

    def test_presentation_sourced_elevation_and_badges(self):
        from models.place import Place
        from services.terrain_elevation import (
            format_topographic_presentation,
            enrich_places_with_topography,
        )

        p1 = Place(
            id="node/101",
            osm_type="node",
            osm_id=101,
            name="Karol Tibba",
            display_name="Karol Tibba",
            terrain_category="hills_peaks",
            latitude=30.9,
            longitude=77.0,
            tags={"natural": "peak", "ele": "2248"},
        )
        p2 = Place(
            id="node/102",
            osm_type="node",
            osm_id=102,
            name="Kasauli Ridge",
            display_name="Kasauli Ridge",
            terrain_category="hills_peaks",
            latitude=30.9,
            longitude=76.96,
            tags={"natural": "peak", "ele": "6260 ft"},
        )
        p3 = Place(
            id="node/103",
            osm_type="node",
            osm_id=103,
            name="Sunset Point",
            display_name="Sunset Point",
            terrain_category="hills_peaks",
            latitude=30.9,
            longitude=76.96,
            tags={"tourism": "viewpoint"},
        )
        p4 = Place(
            id="way/104",
            osm_type="way",
            osm_id=104,
            name="Sukhna Lake",
            display_name="Sukhna Lake",
            terrain_category="lakes",
            latitude=30.74,
            longitude=76.81,
            tags={"natural": "water", "water": "lake"},
        )

        presentations = enrich_places_with_topography([p1, p2, p3, p4])

        # p1: Karol Tibba (Major Summit, Metric OSM)
        pres1 = presentations["node/101"]
        assert pres1.should_render is True
        assert pres1.elevation_display == "2,248 m (OSM verified)"
        assert pres1.elevation_provenance == "OSM tag verified metres"
        assert pres1.category_badge == "🏔️ Major Mountain Summit (>2,000m)"
        assert pres1.local_rank_display == "Local Elevation Rank: #1 among nearby peaks"
        # Must not claim true prominence
        assert "prominence" not in (pres1.local_rank_display or "").lower()
        assert "High elevation and steep terrain" in pres1.safety_advisory

        # p2: Kasauli Ridge (Imperial conversion)
        pres2 = presentations["node/102"]
        assert pres2.should_render is True
        assert "~1,908 m" in pres2.elevation_display
        assert "Converted from 6260 ft" in pres2.elevation_display
        assert "imperial" in pres2.elevation_provenance.lower()
        assert pres2.category_badge == "⛰️ Prominent Regional Peak (1,400–2,000m)"
        assert pres2.local_rank_display == "Local Elevation Rank: #2 among nearby peaks"

        # p3: Sunset Point (Viewpoint without ele tag)
        pres3 = presentations["node/103"]
        assert pres3.should_render is True
        assert pres3.elevation_display == "Unspecified in OSM"
        assert pres3.viewpoint_badge == "🌅 Scenic Viewpoint / Lookout"
        assert "tourism=viewpoint" in pres3.viewpoint_evidence

        # p4: Sukhna Lake (Lake, no elevation, no viewpoint)
        pres4 = presentations["way/104"]
        assert pres4.should_render is False
        assert pres4.elevation_display is None
        assert pres4.viewpoint_badge is None

    def test_presentation_malformed_and_conflicting_tags(self):
        from services.terrain_elevation import (
            compute_topographic_context,
            format_topographic_presentation,
        )

        # Malformed text
        ctx_bad = compute_topographic_context(30.9, 76.9, {"natural": "peak", "ele": "abc-invalid"})
        pres_bad = format_topographic_presentation(ctx_bad, {"natural": "peak", "ele": "abc-invalid"}, "hills_peaks")
        assert pres_bad.should_render is True
        assert pres_bad.elevation_display == "Unspecified in OSM"
        assert pres_bad.elevation_provenance == "Elevation tag missing or unverified"

        # Out-of-bounds elevation (e.g. 15,000m)
        ctx_oob = compute_topographic_context(30.9, 76.9, {"natural": "peak", "ele": "15000"})
        pres_oob = format_topographic_presentation(ctx_oob, {"natural": "peak", "ele": "15000"}, "hills_peaks")
        assert pres_oob.elevation_display == "Unspecified in OSM"

