"""Synthetic Overpass responses and mock helpers for offline unit testing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

FIXTURE_PATH = Path(__file__).parent / "sample_overpass_response.json"


def load_sample_overpass_fixture() -> Dict[str, Any]:
    """Load the canonical synthetic Overpass JSON fixture."""
    with open(FIXTURE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def make_empty_overpass_response() -> Dict[str, Any]:
    """Create an empty synthetic Overpass response payload."""
    return {
        "version": 0.6,
        "generator": "Overpass API (NatureExplorer Synthetic Mock)",
        "osm3s": {"timestamp_osm_base": "2026-10-24T12:00:00Z"},
        "elements": [],
    }


def make_overpass_remark_error(remark: str = "runtime error: Query timed out") -> Dict[str, Any]:
    """Create a synthetic Overpass response indicating runtime timeout/error."""
    return {
        "version": 0.6,
        "generator": "Overpass API (NatureExplorer Synthetic Mock)",
        "remark": remark,
        "elements": [],
    }
