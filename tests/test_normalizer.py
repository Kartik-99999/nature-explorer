"""Unit tests for Overpass element normalization into Place models."""

from models.place import Place
from services.normalizer import (
    evaluate_access,
    extract_representative_coordinates,
    format_display_name,
    normalize_element,
    normalize_elements,
)
from tests.fixtures.mock_overpass_responses import load_sample_overpass_fixture


def test_extract_representative_coordinates_node():
    """Verify coordinate extraction from node elements."""
    node = {"type": "node", "id": 1, "lat": 30.7333, "lon": 76.7794}
    lat, lon, geom_type = extract_representative_coordinates(node)
    assert lat == 30.7333
    assert lon == 76.7794
    assert geom_type == "node_point"


def test_extract_representative_coordinates_way_center():
    """Verify coordinate extraction from way center sub-object."""
    way = {
        "type": "way",
        "id": 2,
        "center": {"lat": 30.7425, "lon": 76.8183},
    }
    lat, lon, geom_type = extract_representative_coordinates(way)
    assert lat == 30.7425
    assert lon == 76.8183
    assert geom_type == "way_center"


def test_extract_representative_coordinates_missing_or_invalid():
    """Missing or invalid coordinates must return None safely."""
    # Missing center in way
    way_no_center = {"type": "way", "id": 3}
    lat, lon, geom_type = extract_representative_coordinates(way_no_center)
    assert lat is None
    assert lon is None
    assert geom_type == "missing"

    # Out of bounds coordinates in node
    node_invalid = {"type": "node", "id": 4, "lat": 95.0, "lon": 76.0}
    lat, lon, geom_type = extract_representative_coordinates(node_invalid)
    assert lat is None
    assert lon is None
    assert geom_type == "invalid"


def test_evaluate_access_rules():
    """Verify honest access evaluation logic."""
    # Explicit public
    status, evidence = evaluate_access({"access": "yes"})
    assert status == "public"
    assert "access=yes" in evidence

    # Permissive
    status, evidence = evaluate_access({"access": "permissive"})
    assert status == "permissive"
    assert "permissive" in evidence.lower()

    # Restricted / Private
    status, evidence = evaluate_access({"access": "private"})
    assert status == "restricted"
    assert "access=private" in evidence

    # Foot restriction
    status, evidence = evaluate_access({"foot": "no"})
    assert status == "restricted"
    assert "foot=no" in evidence

    # No tags -> Unknown
    status, evidence = evaluate_access({})
    assert status == "unknown"
    assert "legal access and entry conditions unverified" in evidence


def test_format_display_name():
    """Verify display name formatting with fallback for unnamed features."""
    # Named feature
    assert format_display_name("Sukhna Lake", "lakes", "way") == "Sukhna Lake"

    # Unnamed river
    assert format_display_name(None, "rivers", "way") == "Unnamed River"

    # Unnamed lake
    assert format_display_name("", "lakes", "way") == "Unnamed Lake"

    # Untyped water body
    assert format_display_name(None, "lakes", "way", tags={"natural": "water"}) == "Unnamed Water Body"

    # Unnamed spring
    assert format_display_name(None, "springs", "node") == "Unnamed Spring"

    # Unclassified unnamed feature
    assert format_display_name(None, "unclassified", "node") == "Unnamed Node Feature"


def test_normalize_elements_from_sample_fixture():
    """Normalize full sample fixture containing named, unnamed, malformed, and duplicate items."""
    fixture = load_sample_overpass_fixture()
    elements = fixture["elements"]

    places, warnings = normalize_elements(elements, requested_terrains=["rivers", "lakes", "hills_peaks"])

    # 8 total elements in fixture: 1 malformed with no coords, 7 valid elements
    assert len(places) == 7
    assert any("missing or invalid representative coordinates" in w for w in warnings)

    # Verify Ghaggar River
    ghaggar = next((p for p in places if p.id == "way/10101"), None)
    assert ghaggar is not None
    assert ghaggar.name == "Ghaggar River"
    assert ghaggar.terrain_category == "rivers"
    assert ghaggar.geometry_type == "way_center"
    assert ghaggar.source_url == "https://www.openstreetmap.org/way/10101"

    # Verify unnamed woodland node
    wood = next((p for p in places if p.id == "node/20202"), None)
    assert wood is not None
    assert wood.name is None
    assert "Unnamed" in wood.display_name
    assert wood.terrain_category == "forests"

    # Verify Sukhna Lake
    lake = next((p for p in places if p.id == "way/30303"), None)
    assert lake is not None
    assert lake.display_name == "Sukhna Lake"
    assert lake.terrain_category == "lakes"
    assert lake.access_status == "public"


def test_normalize_whitespace_name_is_treated_as_unnamed():
    """Verify that whitespace-only names are normalized to None and trigger fallback display name."""
    element = {
        "type": "node",
        "id": 99999,
        "lat": 30.7333,
        "lon": 76.7794,
        "tags": {"natural": "water", "water": "lake", "name": "   \t\n  "},
    }
    place, warning = normalize_element(element, requested_terrains=["lakes"])
    assert warning is None
    assert place is not None
    assert place.name is None
    assert place.display_name == "Unnamed Lake"
