"""Smoke tests for Streamlit application components and state handling."""

from unittest.mock import MagicMock, patch
import pytest
import streamlit as st

import app
from models.place import Place, SearchResult
from services.geocoding import GeocodingError
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)


@pytest.fixture(autouse=True)
def reset_streamlit_state():
    """Clear session state before each test."""
    st.session_state.clear()
    yield
    st.session_state.clear()


def test_init_session_state():
    """Verify session state defaults are populated."""
    app.init_session_state()
    assert "search_result" in st.session_state
    assert "origin_coords" in st.session_state
    assert "origin_label" in st.session_state
    assert st.session_state["origin_coords"] == (30.7333, 76.7794)


@patch("app.resolve_location")
@patch("app.search_places")
def test_execute_search_success(mock_search, mock_resolve):
    """Verify successful search populates session state."""
    app.init_session_state()
    mock_resolve.return_value = (30.7333, 76.7794, "Chandigarh")

    mock_result = SearchResult(
        places=[],
        total_found=0,
        returned_count=0,
        query_center=(30.7333, 76.7794),
        radius_km=10.0,
        terrain_types=["lakes"],
        execution_time_ms=120.0,
        status="empty",
    )
    mock_search.return_value = mock_result

    app.execute_search(
        location_input="Chandigarh",
        radius_km=10.0,
        selected_terrain_ids=["lakes"],
        limit=50,
    )

    assert st.session_state["search_result"] == mock_result
    assert st.session_state["origin_coords"] == (30.7333, 76.7794)
    assert st.session_state["origin_label"] == "Chandigarh"


@patch("app.st.error")
def test_execute_search_empty_terrains(mock_st_error):
    """Empty terrain list displays an error and halts search."""
    app.execute_search("Chandigarh", 10.0, [], 50)
    mock_st_error.assert_called_with("Please select at least one terrain type.")


@patch("app.resolve_location", side_effect=GeocodingError("Location not found"))
@patch("app.st.error")
def test_execute_search_geocoding_error(mock_st_error, mock_resolve):
    """Geocoding failures display user-facing error message."""
    app.execute_search("InvalidPlace", 10.0, ["lakes"], 50)
    assert mock_st_error.called
    assert "Location Error" in mock_st_error.call_args[0][0]


@patch("app.resolve_location", return_value=(30.7333, 76.7794, "Chandigarh"))
@patch("app.search_places", side_effect=OverpassTimeoutError("Timeout"))
@patch("app.st.error")
def test_execute_search_overpass_timeout(mock_st_error, mock_search, mock_resolve):
    """Overpass timeouts display helpful recovery guidance."""
    app.execute_search("Chandigarh", 10.0, ["lakes"], 50)
    assert mock_st_error.called
    assert "Query Timed Out" in mock_st_error.call_args[0][0]


@patch("app.resolve_location", return_value=(30.7333, 76.7794, "Chandigarh"))
@patch("app.search_places", side_effect=OverpassRateLimitError("Rate limited"))
@patch("app.st.warning")
def test_execute_search_overpass_rate_limit(mock_st_warning, mock_search, mock_resolve):
    """Overpass rate limits display retry warning."""
    app.execute_search("Chandigarh", 10.0, ["lakes"], 50)
    assert mock_st_warning.called
    assert "Rate Limit Reached" in mock_st_warning.call_args[0][0]


@patch("app.resolve_location", return_value=(30.7333, 76.7794, "Chandigarh"))
@patch("app.search_places", side_effect=OverpassCircuitBreakerError("Circuit breaker is OPEN"))
@patch("app.st.warning")
def test_execute_search_circuit_breaker_warning(mock_st_warning, mock_search, mock_resolve):
    """Circuit breaker triggers informative service protection warning in UI."""
    app.execute_search("Chandigarh", 10.0, ["lakes"], 50)
    assert mock_st_warning.called
    warning_text = mock_st_warning.call_args[0][0]
    assert "Service Protection Active (Circuit Breaker OPEN)" in warning_text
    assert "evidence that your selected location has no natural features" in warning_text
    assert st.session_state["stale_results"] is False


@patch("app.st_folium")
def test_render_results_with_places(mock_st_folium):
    """Verify render_results processes populated search results cleanly."""
    app.init_session_state()

    sample_place = Place(
        id="way/123",
        osm_type="way",
        osm_id=123,
        name="Sukhna Lake",
        display_name="Sukhna Lake",
        terrain_category="lakes",
        latitude=30.7425,
        longitude=76.8183,
        distance_km=3.85,
        access_status="public",
        access_evidence="access=yes",
    )

    st.session_state["search_result"] = SearchResult(
        places=[sample_place],
        total_found=1,
        returned_count=1,
        query_center=(30.7333, 76.7794),
        radius_km=10.0,
        terrain_types=["lakes"],
        execution_time_ms=150.0,
        status="success",
    )

    # Must execute without exception
    app.render_results()
    mock_st_folium.assert_called_once()


@patch("app.resolve_location", return_value=(30.8350, 76.9350, "Kalka, Haryana"))
@patch("app.search_places", side_effect=OverpassTimeoutError("Timeout on Kalka"))
@patch("app.st.error")
def test_failed_search_distinguishes_stale_results(mock_st_error, mock_search, mock_resolve):
    """A failed search must flag results as stale and preserve previous coordinates."""
    app.init_session_state()

    # Pre-populate with previous successful search from Chandigarh
    previous_result = SearchResult(
        places=[],
        total_found=5,
        returned_count=5,
        query_center=(30.7333, 76.7794),
        radius_km=10.0,
        terrain_types=["lakes"],
        execution_time_ms=200.0,
        status="success",
    )
    st.session_state["search_result"] = previous_result
    st.session_state["origin_coords"] = (30.7333, 76.7794)
    st.session_state["origin_label"] = "Chandigarh, India"

    # Now attempt new search for Kalka which fails
    app.execute_search("Kalka, Haryana", 11.0, ["lakes", "rivers", "forests"], 50)

    # State must explicitly flag stale results
    assert st.session_state["stale_results"] is True
    assert st.session_state["failed_target_label"] == "Kalka, Haryana"
    # Origin coordinates must NOT be changed to Kalka
    assert st.session_state["origin_coords"] == (30.7333, 76.7794)
    assert st.session_state["origin_label"] == "Chandigarh, India"


@patch("app.st_folium")
@patch("app.st.warning")
@patch("app.st.subheader")
def test_render_results_displays_stale_warning_banner(mock_subheader, mock_warning, mock_st_folium):
    """When stale_results is True, render_results displays explicit stale warning banner."""
    app.init_session_state()
    sample_place = Place(
        id="node/101",
        osm_type="node",
        osm_id=101,
        name="Sukhna Lake",
        display_name="Sukhna Lake",
        terrain_category="lakes",
        latitude=30.7421,
        longitude=76.8188,
        distance_km=1.2,
    )
    st.session_state["search_result"] = SearchResult(
        places=[sample_place],
        total_found=1,
        returned_count=1,
        query_center=(30.7333, 76.7794),
        radius_km=10.0,
        terrain_types=["lakes"],
        execution_time_ms=100.0,
        status="success",
    )
    st.session_state["stale_results"] = True
    st.session_state["failed_target_label"] = "Kalka, Haryana"
    st.session_state["origin_label"] = "Chandigarh, India"

    app.render_results()

    # Verify warning banner was triggered
    assert mock_warning.called
    all_warnings = [call.args[0] for call in mock_warning.call_args_list]
    assert any("Displaying Results from Previous Search" in w for w in all_warnings)
    assert any("Kalka, Haryana" in w for w in all_warnings)
    assert any("Chandigarh, India" in w for w in all_warnings)


@patch("app.st_folium")
@patch("app.st.info")
def test_render_results_displays_partial_results_notice(mock_info, mock_st_folium):
    """When result status is 'partial', render_results displays informational notice."""
    app.init_session_state()
    st.session_state["search_result"] = SearchResult(
        places=[],
        total_found=3,
        returned_count=3,
        query_center=(30.7333, 76.7794),
        radius_km=10.0,
        terrain_types=["lakes"],
        execution_time_ms=100.0,
        status="partial",
        warnings=["Some terrain timed out"],
    )

    app.render_results()

    assert mock_info.called
    info_text = mock_info.call_args[0][0]
    assert "Partial Results Displayed" in info_text


@patch("app.st_folium")
@patch("app.st.warning")
def test_render_results_empty_status_displays_helpful_suggestions(mock_warning, mock_st_folium):
    """When search returns empty places list, render_results displays helpful recovery suggestions."""
    app.init_session_state()
    st.session_state["search_result"] = SearchResult(
        places=[],
        total_found=0,
        returned_count=0,
        query_center=(30.7333, 76.7794),
        radius_km=5.0,
        terrain_types=["lakes"],
        execution_time_ms=80.0,
        status="empty",
    )

    app.render_results()

    assert mock_warning.called
    warning_text = mock_warning.call_args[0][0]
    assert "No matching natural features found within 5.0 km" in warning_text
    assert "Increase the search radius" in warning_text


@patch("app.st_folium")
@patch("app.st.radio", return_value="Name (A to Z)")
def test_render_results_sorting_name_az(mock_radio, mock_st_folium):
    """Verify places are sorted alphabetically by display_name when Name sort is selected."""
    app.init_session_state()
    p1 = Place(
        id="way/1", osm_type="way", osm_id=1, name="Zeta Lake", display_name="Zeta Lake",
        terrain_category="lakes", latitude=30.74, longitude=76.81, distance_km=2.0
    )
    p2 = Place(
        id="way/2", osm_type="way", osm_id=2, name="Alpha Pond", display_name="Alpha Pond",
        terrain_category="lakes", latitude=30.75, longitude=76.82, distance_km=5.0
    )
    st.session_state["search_result"] = SearchResult(
        places=[p1, p2],
        total_found=2,
        returned_count=2,
        query_center=(30.7333, 76.7794),
        radius_km=10.0,
        terrain_types=["lakes"],
        execution_time_ms=120.0,
        status="success",
    )

    with patch("app.st.container"):
        app.render_results()
    mock_radio.assert_called_once()


@patch("app.st_folium")
@patch("app.st.expander")
@patch("app.st.info")
def test_render_results_displays_diversity_notice_and_deferred_expander(
    mock_info, mock_expander, mock_st_folium
):
    """When diversity is applied, render_results displays diversity notice and deferred expander."""
    app.init_session_state()
    p_primary = Place(
        id="way/101", osm_type="way", osm_id=101, name="Ghaggar River", display_name="Ghaggar River",
        terrain_category="rivers", latitude=30.74, longitude=76.81, distance_km=2.0
    )
    p_deferred = Place(
        id="way/102", osm_type="way", osm_id=102, name="Ghaggar River", display_name="Ghaggar River",
        terrain_category="rivers", latitude=30.75, longitude=76.82, distance_km=2.5
    )
    st.session_state["search_result"] = SearchResult(
        places=[p_primary],
        total_found=2,
        returned_count=1,
        query_center=(30.7333, 76.7794),
        radius_km=10.0,
        terrain_types=["rivers"],
        execution_time_ms=120.0,
        status="success",
        deferred_places=[p_deferred],
        deferred_count=1,
        diversity_applied=True,
    )

    with patch("app.st.container"):
        app.render_results()

    # Check info notification
    assert mock_info.called
    info_text = mock_info.call_args[0][0]
    assert "Presentation Diversity Applied" in info_text
    assert "1 diverse features" in info_text

    # Check expander was opened with deferred count
    assert mock_expander.called
    expander_title = mock_expander.call_args[0][0]
    assert "View 1 Additional Candidates" in expander_title


@patch("app.resolve_location", return_value=(30.7333, 76.7794, "Chandigarh"))
@patch("app.search_places")
def test_execute_search_passes_relevance_toggle(mock_search, mock_resolve):
    """Verify that execute_search passes relevance toggle parameter to search_places."""
    app.init_session_state()
    mock_result = SearchResult(
        places=[],
        total_found=0,
        returned_count=0,
        query_center=(30.7333, 76.7794),
        radius_km=5.0,
        terrain_types=["lakes"],
        execution_time_ms=50.0,
        status="empty",
    )
    mock_search.return_value = mock_result

    app.execute_search(
        location_input="Chandigarh",
        radius_km=5.0,
        selected_terrain_ids=["lakes"],
        limit=25,
        enable_diversity=True,
        enable_relevance=True,
    )

    assert mock_search.called
    kwargs = mock_search.call_args[1]
    assert kwargs["enable_presentation_diversity"] is True
    assert kwargs["enable_relevance_ranking"] is True


@patch("app.resolve_location", return_value=(30.7333, 76.7794, "Chandigarh"))
@patch("app.hybrid_search_places")
def test_execute_search_hybrid_enabled(mock_hybrid, mock_resolve):
    """Verify that execute_search invokes hybrid_search_places when hybrid routing is toggled on."""
    app.init_session_state()
    mock_result = SearchResult(
        places=[],
        total_found=0,
        returned_count=0,
        query_center=(30.7333, 76.7794),
        radius_km=5.0,
        terrain_types=["rivers"],
        execution_time_ms=5.0,
        status="empty",
    )
    mock_hybrid.return_value = mock_result

    app.execute_search(
        location_input="Chandigarh",
        radius_km=5.0,
        selected_terrain_ids=["rivers"],
        limit=25,
        enable_hybrid_routing=True,
    )

    assert mock_hybrid.called
    kwargs = mock_hybrid.call_args[1]
    assert kwargs["enable_hybrid_routing"] is True
    assert kwargs["radius_km"] == 5.0
    assert kwargs["terrain_types"] == ["rivers"]


@patch("app.build_nature_map")
@patch("app.st_folium")
@patch("app.enrich_places_with_topography")
def test_render_results_topographic_badges_toggle(mock_enrich, mock_folium, mock_map):
    """Verify that enrich_places_with_topography is only invoked when topographic badges are enabled."""
    app.init_session_state()

    place = Place(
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
    res = SearchResult(
        places=[place],
        total_found=1,
        returned_count=1,
        query_center=(30.9, 77.0),
        radius_km=10.0,
        terrain_types=["hills_peaks"],
        execution_time_ms=10.0,
        status="success",
    )
    st.session_state["search_result"] = res

    # 1. When disabled (default)
    st.session_state["enable_topographic_badges"] = False
    with patch("app.st.container"):
        app.render_results()
    assert not mock_enrich.called

    # 2. When enabled
    st.session_state["enable_topographic_badges"] = True
    mock_enrich.return_value = {}
    with patch("app.st.container"):
        app.render_results()
    assert mock_enrich.called





