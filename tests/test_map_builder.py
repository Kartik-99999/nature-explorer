"""Unit tests for Folium map construction and popup rendering."""

import folium
from models.place import Place
from services.map_builder import (
    TERRAIN_COLORS,
    build_nature_map,
    create_feature_popup_html,
)


def make_sample_place(
    osm_type: str = "way",
    osm_id: int = 12345,
    name: str = "Test Lake",
    terrain: str = "lakes",
    lat: float = 30.7425,
    lon: float = 76.8183,
    dist: float = 3.5,
    access: str = "public",
) -> Place:
    """Helper to generate a populated Place instance."""
    return Place(
        id=f"{osm_type}/{osm_id}",
        osm_type=osm_type,
        osm_id=osm_id,
        name=name,
        display_name=name,
        terrain_category=terrain,
        latitude=lat,
        longitude=lon,
        distance_km=dist,
        access_status=access,
        access_evidence=f"access={access}",
        source_url=f"https://www.openstreetmap.org/{osm_type}/{osm_id}",
    )


def test_create_feature_popup_html():
    """Verify popup HTML includes name, access badge, distance, and safe links."""
    p = make_sample_place(name="Sukhna Lake", terrain="lakes", dist=3.85, access="public")
    html_content = create_feature_popup_html(p)

    assert "Sukhna Lake" in html_content
    assert "3.85 km" in html_content
    assert "Public Access" in html_content
    assert "https://www.openstreetmap.org/way/12345" in html_content
    assert "Representative center point" in html_content


def test_build_nature_map_empty_places():
    """Verify map constructs properly when no features are present."""
    fmap = build_nature_map(
        center_lat=30.7333,
        center_lon=76.7794,
        radius_km=10.0,
        places=[],
        center_label="Origin Center",
    )

    assert isinstance(fmap, folium.Map)
    assert fmap.location == [30.7333, 76.7794]

    # Map children must contain circle and origin marker
    children_types = [type(c) for c in fmap._children.values()]
    assert folium.vector_layers.Circle in children_types
    assert folium.map.Marker in children_types


def test_build_nature_map_with_places():
    """Verify map contains feature markers with correct locations."""
    p1 = make_sample_place(osm_id=1, name="Lake 1", terrain="lakes", lat=30.74, lon=76.81)
    p2 = make_sample_place(osm_id=2, name="Forest 1", terrain="forests", lat=30.76, lon=76.80)

    fmap = build_nature_map(
        center_lat=30.7333,
        center_lon=76.7794,
        radius_km=15.0,
        places=[p1, p2],
    )

    markers = [c for c in fmap._children.values() if type(c) is folium.map.Marker]
    # 1 origin marker + 2 feature markers = 3 pin markers
    assert len(markers) == 3


def test_build_nature_map_radius_conversion():
    """Verify radius in km is correctly converted to meters for folium.Circle."""
    fmap = build_nature_map(
        center_lat=30.7333,
        center_lon=76.7794,
        radius_km=12.5,
        places=[],
    )

    circle = next(c for c in fmap._children.values() if isinstance(c, folium.vector_layers.Circle))
    # 12.5 km -> 12500 meters
    assert circle.options.get("radius") == 12500.0
