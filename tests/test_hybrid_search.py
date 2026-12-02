"""Comprehensive test suite for the Hybrid Search Routing Service.

Validates:
1. Feature flag gating (disabled by default, preserving production baseline).
2. Routing to regional SQLite for FULL_COVERAGE locations.
3. Partial-coverage boundary handling and truthful warnings.
4. Live fallback to Overpass for OUT_OF_COVERAGE locations.
5. Cache key isolation between offline and live backends.
6. Safe error handling when live fallback fails (circuit breaker / timeout).
7. Database validity checking (missing file, empty file, invalid schema).
8. Fallback to live search when local index is unavailable or invalid.
9. Distinguishing in-coverage zero results from out-of-coverage results.
10. Preserving deterministic closest vs recommended ranking modes across the hybrid router.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from models.completeness import CoverageStatus
from models.place import Place, SearchResult
from services.cache import SearchCache
from services.hybrid_search import check_database_validity, hybrid_search_places
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassClient,
    OverpassTimeoutError,
)
from tests.fixtures.mock_overpass_responses import load_sample_overpass_fixture


class TestHybridSearchRouting:
    """Validate routing decisions between offline regional index and live Overpass."""

    def test_hybrid_disabled_by_default(self) -> None:
        # Default behavior: routes directly to search_places without hybrid routing
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = load_sample_overpass_fixture()

        res = hybrid_search_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=5.0,
            terrain_types=["rivers"],
            overpass_client=mock_client,
            use_cache=False,
            # enable_hybrid_routing left as None (default False)
        )

        assert res.status == "success"
        # Since mock_client was used, it routed to live engine
        assert mock_client.execute_query.called

    def test_hybrid_full_coverage_routes_to_sqlite(self) -> None:
        # Kalka 5km is strictly inside regional extract
        mock_client = MagicMock(spec=OverpassClient)

        res = hybrid_search_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=5.0,
            terrain_types=["rivers", "forests"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            use_cache=False,
        )

        assert res.status == "success"
        assert res.returned_count > 0
        assert res.telemetry is not None
        assert res.telemetry["backend_used"] == "REGIONAL_OFFLINE_SQLITE"
        assert res.telemetry["backend_router"] == "HYBRID_ROUTER"
        assert res.telemetry["is_offline"] is True
        assert res.telemetry["confirmed_in_coverage"] is True
        # Upstream network client should NOT be called at all
        assert not mock_client.execute_query.called

    def test_hybrid_partial_coverage_preserves_warning(self) -> None:
        # Near southern boundary with 25km radius
        mock_client = MagicMock(spec=OverpassClient)

        res = hybrid_search_places(
            latitude=30.52,
            longitude=76.55,
            radius_km=25.0,
            terrain_types=["forests"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            use_cache=False,
        )

        assert res.status == "partial"
        assert res.telemetry is not None
        assert res.telemetry["backend_used"] == "REGIONAL_OFFLINE_PARTIAL"
        assert res.telemetry["is_offline"] is True
        assert any("extends beyond regional database coverage" in w for w in res.warnings)
        assert not mock_client.execute_query.called

    def test_hybrid_out_of_coverage_falls_back_to_live(self) -> None:
        # New Delhi is completely outside the Kalka-Pinjore regional extract
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = load_sample_overpass_fixture()

        res = hybrid_search_places(
            latitude=28.61,
            longitude=77.20,
            radius_km=5.0,
            terrain_types=["rivers"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            use_cache=False,
        )

        assert res.status in ("success", "empty")
        assert res.telemetry is not None
        assert res.telemetry["backend_used"] == "LIVE_OVERPASS_FALLBACK"
        assert res.telemetry["offline_index_status"] == "AVAILABLE"
        assert res.telemetry["fallback_reason"] == "OUT_OF_COVERAGE"
        assert res.telemetry["is_offline"] is False
        assert any("outside regional offline database coverage" in w for w in res.warnings)
        assert mock_client.execute_query.called

    def test_hybrid_cache_key_isolation(self) -> None:
        cache = SearchCache()
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = load_sample_overpass_fixture()

        # Query 1: Inside coverage (offline)
        res_offline = hybrid_search_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=5.0,
            terrain_types=["rivers"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            cache=cache,
            use_cache=True,
        )

        # Query 2: Outside coverage (live)
        res_live = hybrid_search_places(
            latitude=28.61,
            longitude=77.20,
            radius_km=5.0,
            terrain_types=["rivers"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            cache=cache,
            use_cache=True,
        )

        # Ensure cache keys are segregated
        cached_keys = list(cache._store.keys())
        assert any(":backend_offline_full" in k for k in cached_keys)
        assert any(":backend_live_fallback" in k for k in cached_keys)

    def test_hybrid_live_fallback_handles_circuit_breaker(self) -> None:
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.side_effect = OverpassCircuitBreakerError("Circuit OPEN")

        res = hybrid_search_places(
            latitude=28.61,
            longitude=77.20,
            radius_km=5.0,
            terrain_types=["rivers"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            use_cache=False,
        )

        assert res.status == "error"
        assert res.total_found == 0
        assert "Overpass" in res.warnings[0]
        assert "Circuit OPEN" in res.error_message
        assert res.telemetry is not None
        assert res.telemetry["backend_used"] == "LIVE_OVERPASS_FALLBACK"
        assert res.telemetry["fallback_failed"] is True


class TestHybridDatabaseValidationAndDistinctions:
    """Validate database checking and four-way status distinctions."""

    def test_check_database_validity_real_db(self) -> None:
        real_db = "data/osm/indexed/kalka_morni_nature.db"
        if Path(real_db).exists():
            valid, err = check_database_validity(real_db)
            assert valid is True
            assert err is None

    def test_check_database_validity_missing_file(self) -> None:
        valid, err = check_database_validity("nonexistent_path_nature.db")
        assert valid is False
        assert "does not exist" in str(err)

    def test_check_database_validity_empty_or_corrupt(self, tmp_path: Path) -> None:
        empty_db = tmp_path / "empty.db"
        empty_db.touch()
        valid, err = check_database_validity(str(empty_db))
        assert valid is False
        assert "empty (0 bytes)" in str(err)

        # Corrupt DB missing tables
        corrupt_db = tmp_path / "corrupt.db"
        conn = sqlite3.connect(str(corrupt_db))
        conn.execute("CREATE TABLE dummy (id INT)")
        conn.close()
        valid, err = check_database_validity(str(corrupt_db))
        assert valid is False
        assert "missing required tables" in str(err)

    def test_hybrid_invalid_database_falls_back_to_live(self, tmp_path: Path) -> None:
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = load_sample_overpass_fixture()

        corrupt_db = str(tmp_path / "bad.db")
        Path(corrupt_db).touch()

        res = hybrid_search_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=5.0,
            terrain_types=["rivers"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            db_path=corrupt_db,
            use_cache=False,
        )

        assert res.telemetry is not None
        assert res.telemetry["backend_used"] == "LIVE_OVERPASS_FALLBACK"
        assert res.telemetry["offline_index_status"] == "UNAVAILABLE"
        assert res.telemetry["fallback_reason"] == "LOCAL_INDEX_UNAVAILABLE"
        assert any("Regional offline database is unavailable or invalid" in w for w in res.warnings)
        assert mock_client.execute_query.called

    def test_hybrid_in_coverage_zero_results(self) -> None:
        # Searching for beaches in Kalka (mountain terrain) at small radius yields 0 beaches
        mock_client = MagicMock(spec=OverpassClient)

        res = hybrid_search_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=1.0,
            terrain_types=["beaches"],
            overpass_client=mock_client,
            enable_hybrid_routing=True,
            use_cache=False,
        )

        assert res.status == "empty"
        assert res.returned_count == 0
        assert res.telemetry is not None
        assert res.telemetry["backend_used"] == "REGIONAL_OFFLINE_SQLITE"
        assert res.telemetry["confirmed_in_coverage"] is True
        assert res.telemetry["empty_result_reason"] == "NO_MATCHING_TAGGED_FEATURES"
        # Truthful warning attached
        assert any("confirmed within regional database coverage" in w for w in res.warnings)
        assert not mock_client.execute_query.called

    def test_hybrid_ranking_modes_consistency(self) -> None:
        # Closest mode vs Recommended mode through hybrid search
        mock_client = MagicMock(spec=OverpassClient)

        res_closest = hybrid_search_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=10.0,
            terrain_types=["rivers", "forests", "hills_peaks"],
            ranking_mode="closest",
            enable_hybrid_routing=True,
            use_cache=False,
        )

        res_rec = hybrid_search_places(
            latitude=30.835,
            longitude=76.935,
            radius_km=10.0,
            terrain_types=["rivers", "forests", "hills_peaks"],
            ranking_mode="recommended",
            enable_hybrid_routing=True,
            use_cache=False,
        )

        assert res_closest.status == "success"
        assert res_rec.status == "success"
        assert res_closest.returned_count > 0
        assert res_rec.returned_count > 0

        # Closest mode must be strictly ascending by distance_km
        distances = [p.distance_km for p in res_closest.places if p.distance_km is not None]
        assert distances == sorted(distances)

        # Both modes have zero ineligible quarantined in primary results
        assert all(p.access_status != "restricted" for p in res_closest.places)
        assert all(p.access_status != "restricted" for p in res_rec.places)
