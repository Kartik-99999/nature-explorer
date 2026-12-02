"""Comprehensive test suite for the Regional OSM PBF offline pipeline and search service.

Verifies:
1. Ingestion manifest schema, checksums, and provenance integrity.
2. SQLite database schema, spatial indexes, and metadata entries.
3. Offline search correctness, Haversine distance, and closest vs recommended ranking.
4. Candidate completeness funnel conservation and spatial uncertainty classification.
5. Zero-network offline isolation and input validation.
"""

from __future__ import annotations

import json
import os
import sqlite3
import pytest

from models.completeness import CandidateCompletenessFunnel, SpatialInclusionStatus
from models.place import Place, SearchResult
from services.offline_search import (
    DEFAULT_OFFLINE_DB_PATH,
    compute_bounding_box_for_radius,
    search_offline_places,
)
from services.regional_ingestion import (
    DEFAULT_BBOX,
    DEFAULT_SOURCE_MD5,
    DEFAULT_SOURCE_SHA256,
    IngestedPlaceRecord,
    create_sqlite_database,
)

MANIFEST_PATH = "data/osm/indexed/manifest.json"
DB_PATH = "data/osm/indexed/kalka_morni_nature.db"


class TestManifestAndMetadata:
    """Validate data provenance, checksums, and ingestion manifest."""

    def test_manifest_file_exists_and_valid(self) -> None:
        assert os.path.exists(MANIFEST_PATH), f"Manifest file missing: {MANIFEST_PATH}"
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        assert data["source_md5"] == DEFAULT_SOURCE_MD5
        assert data["source_sha256"] == DEFAULT_SOURCE_SHA256
        assert data["extraction_strategy"] == "smart"
        assert data["database_path"] == DB_PATH
        assert data["total_records"] > 1000
        assert "forests" in data["records_by_category"]
        assert "rivers" in data["records_by_category"]
        assert "lakes" in data["records_by_category"]
        assert "hills_peaks" in data["records_by_category"]
        assert "OpenStreetMap" in data["attribution"]
        assert "ODbL" in data["license"]

    def test_sqlite_database_tables_and_metadata(self) -> None:
        assert os.path.exists(DB_PATH), f"SQLite database missing: {DB_PATH}"
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            # Verify tables exist
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            assert "places" in tables
            assert "place_categories" in tables
            assert "metadata" in tables

            # Verify indexes exist
            indexes = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                ).fetchall()
            }
            assert "idx_places_spatial" in indexes
            assert "idx_places_category" in indexes
            assert "idx_place_cat_lookup" in indexes

            # Verify metadata entries match
            meta = dict(conn.execute("SELECT key, value FROM metadata").fetchall())
            assert meta["source_md5"] == DEFAULT_SOURCE_MD5
            assert meta["source_sha256"] == DEFAULT_SOURCE_SHA256
            assert meta["extraction_strategy"] == "smart"
            assert int(meta["record_count_total"]) > 1000
        finally:
            conn.close()


class TestBoundingBoxMath:
    """Validate bounding-box calculation logic."""

    def test_compute_bounding_box_for_radius(self) -> None:
        min_lat, min_lon, max_lat, max_lon = compute_bounding_box_for_radius(
            center_lat=30.833, center_lon=76.933, radius_km=10.0
        )
        assert min_lat < 30.833 < max_lat
        assert min_lon < 76.933 < max_lon
        # Approx 10 km / 111.32 km/deg ≈ 0.0898 deg
        assert pytest.approx(max_lat - 30.833, abs=0.01) == 0.0898
        assert min_lat >= -90.0
        assert max_lat <= 90.0


class TestOfflineSearchPipeline:
    """Validate offline search engine execution, distance sorting, and modes."""

    def test_search_offline_places_closest_mode(self) -> None:
        # Kalka coordinates
        res = search_offline_places(
            latitude=30.833,
            longitude=76.933,
            radius_km=10.0,
            terrain_types=["forests", "rivers", "hills_peaks"],
            limit=20,
            ranking_mode="closest",
        )

        assert isinstance(res, SearchResult)
        assert res.status == "success"
        assert res.returned_count > 0
        assert res.ranking_mode == "closest"
        assert res.telemetry is not None
        assert res.telemetry["data_source"] == "OFFLINE_REGIONAL_SQLITE"
        assert res.telemetry["is_offline"] is True
        assert res.execution_time_ms < 50.0  # Ultra-fast local execution

        # Verify distance ordering (non-decreasing)
        distances = [p.distance_km for p in res.places if p.distance_km is not None]
        assert distances == sorted(distances)

    def test_search_offline_places_recommended_mode(self) -> None:
        # Search around Kalka
        res = search_offline_places(
            latitude=30.833,
            longitude=76.933,
            radius_km=15.0,
            terrain_types=["rivers", "lakes", "hills_peaks", "forests"],
            limit=15,
            ranking_mode="recommended",
        )

        assert res.status == "success"
        assert res.ranking_mode == "recommended"
        assert res.returned_count > 0

        # In recommended mode, named features with strong evidence rank near top
        named_in_top = sum(1 for p in res.places[:5] if p.name is not None)
        assert named_in_top >= 2, "Recommended mode should promote identifiable named features"

    def test_search_offline_places_category_filter(self) -> None:
        # Search for lakes specifically (e.g. Tikkar Taal, Sukhna Lake)
        res = search_offline_places(
            latitude=30.740,
            longitude=76.820,
            radius_km=10.0,
            terrain_types=["lakes"],
            limit=10,
        )

        assert res.status == "success"
        for place in res.places:
            assert place.terrain_category == "lakes"

        # Sukhna Lake should be discovered near Chandigarh (30.74, 76.82)
        lake_names = [p.display_name for p in res.places]
        assert any("Sukhna" in name for name in lake_names)

    def test_extended_geometry_uncertainty_semantics(self) -> None:
        # Search at a location where large forests cross the query boundary
        res = search_offline_places(
            latitude=30.833,
            longitude=76.933,
            radius_km=5.0,
            terrain_types=["forests"],
            limit=20,
        )

        assert res.status == "success"
        extended_features = [
            p for p in res.places
            if p.spatial_status == "EXTENDED_GEOMETRY_INTERSECTING"
        ]

        if extended_features:
            sample = extended_features[0]
            assert sample.bounds is not None
            assert sample.center_distance_km is not None
            # Extended geometry distance explanation should be truthful
            dist_display = sample.format_distance_display(query_radius_km=5.0)
            assert (
                "enters search area" in dist_display
                or "nearest geometry" in dist_display
            )

    def test_completeness_funnel_conservation(self) -> None:
        res = search_offline_places(
            latitude=30.833,
            longitude=76.933,
            radius_km=10.0,
            terrain_types=["forests", "rivers", "hills_peaks"],
            limit=5,
        )

        funnel = res.funnel
        assert isinstance(funnel, CandidateCompletenessFunnel)
        assert funnel.is_conservation_preserved is True
        assert funnel.stage_8_primary_presented == res.returned_count
        assert funnel.stage_9_diversity_deferred == res.deferred_count
        assert (
            funnel.stage_8_primary_presented
            + funnel.stage_9_diversity_deferred
            + funnel.stage_10_limit_truncated
            == funnel.stage_7_eligible_candidates
        )

    def test_search_offline_input_validation(self) -> None:
        # Invalid coordinates
        with pytest.raises(ValueError):
            search_offline_places(latitude=95.0, longitude=76.0, radius_km=5.0, terrain_types=["forests"])

        # Negative radius
        with pytest.raises(ValueError):
            search_offline_places(latitude=30.0, longitude=76.0, radius_km=-5.0, terrain_types=["forests"])

        # Invalid category
        with pytest.raises(ValueError):
            search_offline_places(latitude=30.0, longitude=76.0, radius_km=5.0, terrain_types=["invalid_biome"])

        # Invalid ranking mode
        with pytest.raises(ValueError):
            search_offline_places(
                latitude=30.0, longitude=76.0, radius_km=5.0, terrain_types=["forests"], ranking_mode="hyper_fast"
            )

        # Missing database
        with pytest.raises(FileNotFoundError):
            search_offline_places(
                latitude=30.0,
                longitude=76.0,
                radius_km=5.0,
                terrain_types=["forests"],
                db_path="non_existent.db",
            )
