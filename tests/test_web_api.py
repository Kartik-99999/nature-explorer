"""Automated tests for the standalone Starlette Web API and serializers (zero live Overpass calls)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import MagicMock
import pytest

from models.completeness import CandidateCompletenessFunnel
from models.place import Place, SearchResult
from services.cache import SearchCache
from services.geocoding import GeocodingError
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassClient,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from tests.fixtures.mock_overpass_responses import load_sample_overpass_fixture
from web.api import create_app


async def _asgi_request(
    app,
    method: str,
    path: str,
    json_body: dict | str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Minimal pure-ASGI test invoker so API tests do not depend on httpx."""
    raw_body = b""
    headers = []
    if json_body is not None:
        raw_body = (
            json_body.encode("utf-8")
            if isinstance(json_body, str)
            else json.dumps(json_body).encode("utf-8")
        )
        headers.append((b"content-type", b"application/json"))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 54321),
        "server": ("127.0.0.1", 8000),
    }

    sent_once = False
    done_event = asyncio.Event()

    async def receive():
        nonlocal sent_once
        if not sent_once:
            sent_once = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        await done_event.wait()
        return {"type": "http.disconnect"}

    response_status = 500
    response_headers: dict[str, str] = {}
    response_chunks: list[bytes] = []

    async def send(message):
        nonlocal response_status, response_headers
        if message["type"] == "http.response.start":
            response_status = message["status"]
            response_headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            response_chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                done_event.set()

    await app(scope, receive, send)
    return response_status, response_headers, b"".join(response_chunks)


def call_api(app, method: str, path: str, json_body=None):
    status, headers, body = asyncio.run(_asgi_request(app, method, path, json_body))
    parsed = None
    if headers.get("content-type", "").startswith("application/json"):
        parsed = json.loads(body.decode("utf-8"))
    return status, headers, body, parsed


class TestWebApiMetadataAndStatic:
    """Verify health, config, coverage, and static UI serving without Streamlit."""

    def test_health_and_defaults(self):
        mock_client = MagicMock(spec=OverpassClient)
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(app, "GET", "/api/health")
        assert status == 200
        assert data["status"] == "ok"
        assert data["streamlit_required"] is False
        assert data["feature_flags"]["default_ranking_mode"] == "closest"
        assert data["feature_flags"]["enable_hybrid_routing"] is False
        assert data["feature_flags"]["enable_topographic_badges"] is False
        assert data["feature_flags"]["enable_relevance_ranking"] is False

    def test_config_and_coverage_endpoints(self):
        mock_client = MagicMock(spec=OverpassClient)
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status_cfg, _, _, cfg = call_api(app, "GET", "/api/config")
        assert status_cfg == 200
        assert len(cfg["presets"]) >= 5
        terrain_ids = {t["id"] for t in cfg["terrains"]}
        assert {"rivers", "lakes", "hills_peaks", "forests", "springs"}.issubset(terrain_ids)
        assert cfg["defaults"]["enable_hybrid_routing"] is False
        assert cfg["defaults"]["enable_topographic_badges"] is False

        status_cov, _, _, cov = call_api(app, "GET", "/api/coverage")
        assert status_cov == 200
        if Path("data/osm/indexed/kalka_morni_nature.db").exists():
            assert cov["available"] is True
            assert cov["coverage_bbox"]["min_lat"] == pytest.approx(30.5)

    def test_static_frontend_served_and_traversal_blocked(self, tmp_path: Path):
        app = create_app(overpass_client=MagicMock(spec=OverpassClient), cache=SearchCache())
        status, headers, body, _ = call_api(app, "GET", "/")
        assert status == 200
        assert "text/html" in headers.get("content-type", "")
        assert headers.get("cache-control") == "no-cache"
        assert b"Nature Explorer" in body

        # Traversal protection must deny parent files
        bad_status, _, _, bad_json = call_api(app, "GET", "/../app.py")
        assert bad_status == 404
        assert bad_json["error"]["code"] == "ASSET_NOT_FOUND"

        # Sibling-prefix directories (e.g. static_secret next to static) must be blocked cleanly
        static_dir = tmp_path / "static"
        assets_dir = static_dir / "assets"
        assets_dir.mkdir(parents=True)
        (static_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        (assets_dir / "app-test.js").write_text("console.log('ok');", encoding="utf-8")
        sibling_secret = tmp_path / "static_secret" / "token.txt"
        sibling_secret.parent.mkdir(parents=True)
        sibling_secret.write_text("secret", encoding="utf-8")

        scoped_app = create_app(
            overpass_client=MagicMock(spec=OverpassClient),
            cache=SearchCache(),
            static_dir=static_dir,
        )
        ok_status, ok_headers, ok_body, _ = call_api(scoped_app, "GET", "/assets/app-test.js")
        assert ok_status == 200
        assert "immutable" in ok_headers.get("cache-control", "")
        assert ok_body == b"console.log('ok');"

        sib_status, _, _, sib_json = call_api(scoped_app, "GET", "/../static_secret/token.txt")
        assert sib_status == 404
        assert sib_json["error"]["code"] == "ASSET_NOT_FOUND"


class TestWebApiSearchAndHybridRouting:
    """Verify live default, 4-way hybrid routing outcomes, and error mapping."""

    def test_default_search_uses_live_engine_not_offline(self):
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = load_sample_overpass_fixture()
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "location": "30.7425, 76.8183",
                "radius_km": 5.0,
                "terrain_types": ["rivers"],
                "use_cache": False,
            },
        )
        assert status == 200
        assert mock_client.execute_query.called
        assert data["ranking_mode"] == "closest"
        assert data["routing"]["mode"] == "live_default"
        assert data["routing"]["hybrid_requested"] is False
        assert data["topography_summary"]["enabled"] is False

    def test_hybrid_in_coverage_results_uses_sqlite(self):
        mock_client = MagicMock(spec=OverpassClient)
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 30.835,
                "longitude": 76.935,
                "radius_km": 5.0,
                "terrain_types": ["rivers", "forests"],
                "enable_hybrid_routing": True,
                "use_cache": False,
            },
        )
        assert status == 200
        assert not mock_client.execute_query.called
        assert data["routing"]["mode"] == "offline_full_results"
        assert data["routing"]["confirmed_in_coverage"] is True
        assert data["returned_count"] > 0
        assert data["funnel"]["conservation_verified"] is True

    def test_hybrid_in_coverage_zero_results(self):
        mock_client = MagicMock(spec=OverpassClient)
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 30.835,
                "longitude": 76.935,
                "radius_km": 1.0,
                "terrain_types": ["beaches"],
                "enable_hybrid_routing": True,
                "use_cache": False,
            },
        )
        assert status == 200
        assert not mock_client.execute_query.called
        assert data["status"] == "empty"
        assert data["routing"]["mode"] == "offline_full_empty"
        assert data["routing"]["confirmed_in_coverage"] is True

    def test_hybrid_out_of_coverage_falls_back_to_live(self):
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = load_sample_overpass_fixture()
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 28.61,
                "longitude": 77.20,
                "radius_km": 5.0,
                "terrain_types": ["rivers"],
                "enable_hybrid_routing": True,
                "use_cache": False,
            },
        )
        assert status == 200
        assert mock_client.execute_query.called
        assert data["routing"]["mode"] == "live_fallback_out_of_coverage"
        assert data["routing"]["fallback_reason"] == "OUT_OF_COVERAGE"

    def test_hybrid_invalid_db_falls_back_to_live(self, tmp_path: Path):
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = load_sample_overpass_fixture()
        bad_db = tmp_path / "broken.db"
        bad_db.touch()

        app = create_app(
            overpass_client=mock_client,
            cache=SearchCache(),
            db_path=str(bad_db),
        )

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 30.835,
                "longitude": 76.935,
                "radius_km": 5.0,
                "terrain_types": ["rivers"],
                "enable_hybrid_routing": True,
                "use_cache": False,
            },
        )
        assert status == 200
        assert mock_client.execute_query.called
        assert data["routing"]["mode"] == "live_fallback_index_unavailable"
        assert data["routing"]["fallback_reason"] == "LOCAL_INDEX_UNAVAILABLE"

    def test_search_error_mapping(self):
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.side_effect = OverpassRateLimitError("HTTP 429 rate limit exceeded")
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 30.7333,
                "longitude": 76.7794,
                "radius_km": 5.0,
                "terrain_types": ["lakes"],
                "use_cache": False,
            },
        )
        assert status == 429
        assert data["error"]["code"] == "OVERPASS_RATE_LIMIT"

        # Invalid JSON body
        status_bad, _, _, err_bad = call_api(app, "POST", "/api/search", "{invalid")
        assert status_bad == 400
        assert err_bad["error"]["code"] == "INVALID_JSON"

        # Geocoding failure
        app_geo = create_app(
            overpass_client=mock_client,
            cache=SearchCache(),
            resolve_location_fn=MagicMock(side_effect=GeocodingError("Place unknown")),
        )
        status_geo, _, _, err_geo = call_api(
            app_geo,
            "POST",
            "/api/search",
            {"location": "NowherePlace", "radius_km": 5.0},
        )
        assert status_geo == 400
        assert err_geo["error"]["code"] == "GEOCODING_ERROR"


class TestWebApiTopographyAndGeometryProbe:
    """Verify opt-in topographic enrichment and on-demand geometry resolution endpoint."""

    def test_topography_enrichment_with_hybrid_peaks(self):
        mock_client = MagicMock(spec=OverpassClient)
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 30.9013,
                "longitude": 76.9649,
                "radius_km": 15.0,
                "terrain_types": ["hills_peaks"],
                "ranking_mode": "recommended",
                "enable_hybrid_routing": True,
                "enable_topographic_badges": True,
                "use_cache": False,
            },
        )
        assert status == 200
        assert data["topography_summary"]["enabled"] is True
        assert data["topography_summary"]["elevated_count"] > 0
        # Verify honest terminology: never label local rank as saddle-col prominence
        assert "not classical saddle-col topographic prominence" in data["topography_summary"]["terminology_note"]
        topographic_cards = [p for p in data["places"] if p.get("topographic", {}).get("should_render")]
        assert len(topographic_cards) > 0
        sample = topographic_cards[0]["topographic"]
        assert "High elevation and steep terrain" in sample["safety_advisory"]

    def test_geometry_resolve_endpoint(self):
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.return_value = {
            "elements": [
                {
                    "type": "way",
                    "id": 99001,
                    "geometry": [
                        {"lat": 30.7425, "lon": 76.8183},
                        {"lat": 30.7440, "lon": 76.8200},
                    ],
                }
            ]
        }
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/geometry/resolve",
            {
                "osm_type": "way",
                "osm_id": 99001,
                "query_lat": 30.7425,
                "query_lon": 76.8183,
                "radius_km": 2.0,
            },
        )
        assert status == 200
        assert data["outcome"] == "RESOLVED_INSIDE"
        assert data["is_verified_inside"] is True
        assert mock_client.execute_query.called

        # Invalid OSM type returns 422
        bad_status, _, _, bad_data = call_api(
            app,
            "POST",
            "/api/geometry/resolve",
            {
                "osm_type": "invalid_kind",
                "osm_id": 99001,
                "query_lat": 30.7425,
                "query_lon": 76.8183,
                "radius_km": 2.0,
            },
        )
        assert bad_status == 422
        assert bad_data["error"]["code"] == "INVALID_OSM_TARGET"


class TestWebModuleExecutionAndRecoveryDetails:
    """Verify warning-free module launch and offline coverage metadata in 502/503/429 responses."""

    def test_module_execution_emits_no_runtime_warning(self):
        import subprocess
        import sys

        script = (
            "import runpy, unittest.mock\n"
            "with unittest.mock.patch('uvicorn.run'):\n"
            "    runpy.run_module('web.api', run_name='__main__')\n"
            "    runpy.run_module('web', run_name='__main__')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-W", "error::RuntimeWarning", "-c", script],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"Unexpected warning/failure: {proc.stderr}"

    def test_upstream_error_exposes_offline_coverage_hints(self):
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.side_effect = OverpassCircuitBreakerError(
            "Circuit breaker OPEN; upstream request skipped"
        )
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        # Inside North India extract (Chandigarh / Kalka)
        status, _, _, data_in = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 30.7425,
                "longitude": 76.8183,
                "radius_km": 10.0,
                "terrain_types": ["lakes"],
                "use_cache": False,
            },
        )
        assert status == 503
        assert data_in["error"]["code"] == "CIRCUIT_BREAKER_OPEN"
        details_in = data_in["error"]["details"]
        assert details_in["offline_index_available"] is True
        assert details_in["within_offline_coverage"] is True

        # Outside North India extract (Delhi) -> 502 upstream failure still reports coverage flag honestly
        mock_client.execute_query.side_effect = OverpassCircuitBreakerError("Upstream unavailable")
        status_out, _, _, data_out = call_api(
            app,
            "POST",
            "/api/search",
            {
                "latitude": 28.61,
                "longitude": 77.20,
                "radius_km": 5.0,
                "terrain_types": ["lakes"],
                "use_cache": False,
            },
        )
        assert status_out in (502, 503)
        details_out = data_out["error"]["details"]
        assert details_out["offline_index_available"] is True
        assert details_out["within_offline_coverage"] is False


class TestHybridFallbackErrorStatusMapping:
    """Ensure hybrid live-fallback failures return proper HTTP status codes and recovery flags."""

    def test_hybrid_out_of_coverage_circuit_open_returns_503_not_200(self) -> None:
        mock_client = MagicMock(spec=OverpassClient)
        mock_client.execute_query.side_effect = OverpassCircuitBreakerError(
            "Circuit breaker OPEN; upstream request skipped"
        )
        app = create_app(overpass_client=mock_client, cache=SearchCache())

        status, _, _, data = call_api(
            app,
            "POST",
            "/api/search",
            {
                "location": "28.6139, 77.2090",
                "radius_km": 10.0,
                "terrain_types": ["rivers", "forests"],
                "enable_hybrid_routing": True,
            },
        )
        assert status == 503
        assert data["error"]["code"] == "CIRCUIT_BREAKER_OPEN"
        details = data["error"]["details"]
        assert details["offline_index_available"] is True
        assert details["within_offline_coverage"] is False
        assert details["coverage_status"] == "OUT_OF_COVERAGE"
        assert details["fallback_reason"] == "OUT_OF_COVERAGE"
        assert details["hybrid_routing"] is True

    def test_hybrid_invalid_db_timeout_returns_504_and_query_error_returns_400(self, tmp_path: Path) -> None:
        bad_db = tmp_path / "broken.db"
        bad_db.touch()

        mock_timeout_client = MagicMock(spec=OverpassClient)
        mock_timeout_client.execute_query.side_effect = OverpassTimeoutError("Gateway Timeout 504")
        app_timeout = create_app(
            overpass_client=mock_timeout_client,
            cache=SearchCache(),
            db_path=str(bad_db),
        )
        status_to, _, _, data_to = call_api(
            app_timeout,
            "POST",
            "/api/search",
            {
                "location": "30.7425, 76.8183",
                "radius_km": 10.0,
                "terrain_types": ["rivers"],
                "enable_hybrid_routing": True,
            },
        )
        assert status_to == 504
        assert data_to["error"]["code"] == "OVERPASS_TIMEOUT"
        assert data_to["error"]["details"]["fallback_reason"] == "LOCAL_INDEX_UNAVAILABLE"
        assert data_to["error"]["details"]["hybrid_routing"] is True

        mock_query_client = MagicMock(spec=OverpassClient)
        mock_query_client.execute_query.side_effect = OverpassQueryError("HTTP 400 Bad Request")
        app_query = create_app(overpass_client=mock_query_client, cache=SearchCache())
        status_q, _, _, data_q = call_api(
            app_query,
            "POST",
            "/api/search",
            {
                "location": "30.7425, 76.8183",
                "radius_km": 5.0,
                "terrain_types": ["rivers"],
                "enable_hybrid_routing": False,
            },
        )
        assert status_q == 400
        assert data_q["error"]["code"] == "OVERPASS_QUERY_ERROR"
