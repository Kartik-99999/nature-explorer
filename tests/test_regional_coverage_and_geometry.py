"""Tests for regional coverage boundary handling and exact geometry distance calculation."""

from __future__ import annotations

import json
import pytest

from models.completeness import CoverageStatus, SpatialInclusionStatus
from services.offline_search import (
    DEFAULT_OFFLINE_DB_PATH,
    compute_bounding_box_for_radius,
    evaluate_regional_coverage,
    get_database_coverage_bbox,
    min_distance_to_geojson_coords_m,
    search_offline_places,
)

# Reference BBox for Kalka-Pinjore-Morni: (76.50, 30.50, 77.25, 31.05)
STUDY_BBOX = (76.50, 30.50, 77.25, 31.05)


class TestRegionalCoverageEvaluation:
    """Validate coverage detection: FULL_COVERAGE, PARTIAL_COVERAGE, OUT_OF_COVERAGE."""

    def test_database_coverage_bbox_extraction(self) -> None:
        bbox = get_database_coverage_bbox(DEFAULT_OFFLINE_DB_PATH)
        assert bbox is not None
        min_lon, min_lat, max_lon, max_lat = bbox
        assert min_lon == 76.50
        assert min_lat == 30.50
        assert max_lon == 77.25
        assert max_lat == 31.05

    def test_coverage_status_full(self) -> None:
        status, ratio = evaluate_regional_coverage(
            latitude=30.835, longitude=76.935, radius_km=5.0, bbox=STUDY_BBOX
        )
        assert status == CoverageStatus.FULL_COVERAGE
        assert ratio == 1.0

    def test_coverage_status_partial_at_boundary(self) -> None:
        # Near southern/western corner with 25 km radius
        status, ratio = evaluate_regional_coverage(
            latitude=30.52, longitude=76.55, radius_km=25.0, bbox=STUDY_BBOX
        )
        assert status == CoverageStatus.PARTIAL_COVERAGE
        assert 0.0 < ratio < 0.9

    def test_coverage_status_out_of_coverage(self) -> None:
        # New Delhi (28.61, 77.20), ~240 km away
        status, ratio = evaluate_regional_coverage(
            latitude=28.61, longitude=77.20, radius_km=10.0, bbox=STUDY_BBOX
        )
        assert status == CoverageStatus.OUT_OF_COVERAGE
        assert ratio == 0.0


class TestOfflineSearchCoverageBehavior:
    """Verify search behavior under different regional coverage states."""

    def test_search_out_of_coverage_returns_unsupported_status(self) -> None:
        # Search in Delhi should NOT return a deceptive 'empty' status
        res = search_offline_places(
            latitude=28.61,
            longitude=77.20,
            radius_km=10.0,
            terrain_types=["rivers", "lakes", "forests"],
        )
        assert res.status == "out_of_coverage"
        assert res.returned_count == 0
        assert res.telemetry is not None
        assert res.telemetry["coverage_status"] == CoverageStatus.OUT_OF_COVERAGE.value
        assert any("outside the regional database coverage" in w for w in res.warnings)

    def test_search_partial_coverage_emits_boundary_warning(self) -> None:
        # Search near the edge of regional coverage
        res = search_offline_places(
            latitude=30.52,
            longitude=76.55,
            radius_km=25.0,
            terrain_types=["forests", "rivers"],
        )
        assert res.status == "partial"
        assert res.telemetry is not None
        assert res.telemetry["coverage_status"] == CoverageStatus.PARTIAL_COVERAGE.value
        assert any("extends beyond regional database coverage" in w for w in res.warnings)


class TestExactGeometryDistance:
    """Verify exact coordinate-level distance calculation for ways and polygons."""

    def test_min_distance_to_geojson_linestring(self) -> None:
        geom = {
            "type": "LineString",
            "coordinates": [[76.930, 30.830], [76.940, 30.840]],
        }
        # Point right at the start of the linestring
        dist_m = min_distance_to_geojson_coords_m(30.830, 76.930, geom)
        assert dist_m is not None
        assert pytest.approx(dist_m, abs=1.0) == 0.0

    def test_exact_geometry_distance_assigned_to_places(self) -> None:
        # Search in Kalka for rivers with exact_geometry=True
        res = search_offline_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=10.0,
            terrain_types=["rivers"],
            limit=5,
            exact_geometry=True,
        )
        assert res.status == "success"
        assert res.returned_count > 0

        # Features with stored geometry should have nearest_geometry_distance_km populated
        geom_places = [p for p in res.places if p.geometry_type != "node_point"]
        assert len(geom_places) > 0
        for p in geom_places:
            assert p.nearest_geometry_distance_km is not None
            assert p.distance_method == "exact_nearest_geometry"
            assert "nearest geometry" in p.distance_display
