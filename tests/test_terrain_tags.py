"""Unit tests for terrain configuration and tag mapping."""

import pytest

from config.terrain_tags import (
    TERRAIN_REGISTRY,
    TagClause,
    TerrainDefinition,
    get_terrain_definition,
    infer_terrains_from_tags,
    list_available_terrains,
    match_tags_to_terrain,
    validate_terrain_ids,
)


def test_terrain_registry_contains_mandatory_categories():
    """Verify all mandatory terrain categories are declared in the registry."""
    mandatory = [
        "rivers",
        "streams",
        "lakes",
        "ponds",
        "waterfalls",
        "hills_peaks",
        "forests",
        "beaches",
    ]
    for m in mandatory:
        definition = get_terrain_definition(m)
        assert definition is not None, f"Mandatory terrain {m} not found in registry"
        assert definition.id == m
        assert len(definition.clauses) > 0


def test_tag_clause_predicate_and_logic():
    """Test that a TagClause requires all required tags to be present (AND condition)."""
    clause = TagClause(required_tags={"natural": "water", "water": "lake"})

    # Both present -> matches
    assert clause.matches({"natural": "water", "water": "lake", "name": "Lake"}) is True

    # Missing one tag -> does not match
    assert clause.matches({"natural": "water"}) is False
    assert clause.matches({"water": "lake"}) is False
    assert clause.matches({"natural": "wood"}) is False


def test_tag_clause_exclude_logic():
    """Test that TagClause respects exclude_tags."""
    clause = TagClause(
        required_tags={"natural": "water"},
        exclude_tags={"water": "wastewater"},
    )
    assert clause.matches({"natural": "water", "water": "lake"}) is True
    assert clause.matches({"natural": "water", "water": "wastewater"}) is False


def test_tag_clause_to_overpass_selector():
    """Test formatting of TagClause into Overpass QL selector snippets."""
    clause1 = TagClause(required_tags={"waterway": "river"})
    assert clause1.to_overpass_selector() == '["waterway"="river"]'

    clause2 = TagClause(
        required_tags={"natural": "water", "water": "lake"},
        exclude_tags={"access": "private"},
    )
    assert '["natural"="water"]' in clause2.to_overpass_selector()
    assert '["water"="lake"]' in clause2.to_overpass_selector()
    assert '["access"!="private"]' in clause2.to_overpass_selector()


def test_terrain_definition_or_alternatives():
    """Verify that multiple clauses in a TerrainDefinition act as OR alternatives."""
    definition = get_terrain_definition("forests")
    assert definition is not None

    # natural=wood should match
    assert definition.matches({"natural": "wood", "name": "Deep Woods"}) is True

    # landuse=forest should match
    assert definition.matches({"landuse": "forest", "name": "Pine Reserve"}) is True

    # Unrelated tags should not match
    assert definition.matches({"highway": "primary"}) is False


def test_validate_terrain_ids_valid():
    """Test valid terrain category resolution."""
    res = validate_terrain_ids(["rivers", "Lakes", "forests"])
    assert res == ["rivers", "lakes", "forests"]


def test_validate_terrain_ids_empty():
    """Test that an empty selection raises ValueError."""
    with pytest.raises(ValueError, match="At least one terrain type must be selected"):
        validate_terrain_ids([])


def test_validate_terrain_ids_unknown():
    """Test that unknown terrain IDs raise ValueError with helpful error message."""
    with pytest.raises(ValueError, match="Unknown terrain type"):
        validate_terrain_ids(["rivers", "volcanoes_underwater", "mountains_of_mars"])


def test_infer_terrains_from_tags():
    """Test reverse inference of terrain categories from OSM tags."""
    assert "rivers" in infer_terrains_from_tags({"waterway": "river"})
    assert "streams" in infer_terrains_from_tags({"waterway": "stream"})
    assert "waterfalls" in infer_terrains_from_tags({"waterway": "waterfall"})
    assert "hills_peaks" in infer_terrains_from_tags({"natural": "peak", "ele": "1200"})
    assert "beaches" in infer_terrains_from_tags({"natural": "beach"})
    assert "springs" in infer_terrains_from_tags({"natural": "spring"})
    assert "lakes" in infer_terrains_from_tags({"natural": "water"})
    # Industrial wastewater should NOT match registered nature categories
    assert "lakes" not in infer_terrains_from_tags({"natural": "water", "water": "wastewater"})


def test_springs_terrain_definition():
    """Verify freshwater springs definition and properties."""
    defn = get_terrain_definition("springs")
    assert defn is not None
    assert defn.singular_name == "Spring"
    assert defn.matches({"natural": "spring"}) is True
    assert defn.matches({"waterway": "river"}) is False


def test_untyped_natural_water_in_lakes():
    """Verify natural=water without subtag matches lakes while excluding ponds and drains."""
    defn = get_terrain_definition("lakes")
    assert defn is not None
    assert defn.matches({"natural": "water"}) is True
    assert defn.matches({"natural": "water", "water": "pond"}) is False
    assert defn.matches({"natural": "water", "water": "wastewater"}) is False
    assert defn.matches({"natural": "water", "waterway": "drain"}) is False


def test_list_available_terrains():
    """Ensure listing available terrains returns all registered entries."""
    terrains = list_available_terrains()
    assert len(terrains) == len(TERRAIN_REGISTRY)
    ids = {t.id for t in terrains}
    assert "rivers" in ids
    assert "hills_peaks" in ids
