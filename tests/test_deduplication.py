"""Unit tests for place deduplication logic."""

from models.place import Place
from services.deduplication import deduplicate_places


def make_test_place(osm_type: str, osm_id: int, name: str, lat: float = 30.0, lon: float = 76.0) -> Place:
    """Helper to generate a lightweight Place instance for testing."""
    return Place(
        id=f"{osm_type}/{osm_id}",
        osm_type=osm_type,
        osm_id=osm_id,
        name=name,
        display_name=name,
        terrain_category="rivers",
        latitude=lat,
        longitude=lon,
    )


def test_deduplicate_removes_identical_osm_objects():
    """Identical (osm_type, osm_id) pairs must be collapsed to the first occurrence."""
    p1 = make_test_place("way", 100, "Ghaggar River Segment 1")
    p2 = make_test_place("way", 100, "Ghaggar River Segment 1 Duplicate")
    p3 = make_test_place("node", 200, "Observation Point")

    deduped, removed_count = deduplicate_places([p1, p2, p3])
    assert len(deduped) == 2
    assert removed_count == 1
    assert deduped[0].id == "way/100"
    assert deduped[1].id == "node/200"


def test_deduplicate_preserves_distinct_features_with_identical_names():
    """Distinct physical features sharing the same name must NEVER be merged."""
    # Two distinct river segments or distinct streams with the same name
    p1 = make_test_place("way", 101, "Ghaggar River", lat=30.71, lon=76.84)
    p2 = make_test_place("way", 102, "Ghaggar River", lat=30.65, lon=76.80)
    p3 = make_test_place("node", 103, "Ghaggar River", lat=30.60, lon=76.75)

    deduped, removed_count = deduplicate_places([p1, p2, p3])
    assert len(deduped) == 3
    assert removed_count == 0
    assert {p.id for p in deduped} == {"way/101", "way/102", "node/103"}


def test_deduplicate_preserves_unnamed_distinct_features():
    """Unnamed features with distinct OSM IDs must all be preserved."""
    p1 = make_test_place("node", 1, "Unnamed Stream")
    p2 = make_test_place("node", 2, "Unnamed Stream")
    p3 = make_test_place("way", 3, "Unnamed Stream")

    deduped, removed_count = deduplicate_places([p1, p2, p3])
    assert len(deduped) == 3
    assert removed_count == 0


def test_deduplicate_same_id_different_types():
    """OSM IDs are scoped by type; node/100 and way/100 are different entities."""
    p1 = make_test_place("node", 100, "Node 100")
    p2 = make_test_place("way", 100, "Way 100")
    p3 = make_test_place("relation", 100, "Relation 100")

    deduped, removed_count = deduplicate_places([p1, p2, p3])
    assert len(deduped) == 3
    assert removed_count == 0
