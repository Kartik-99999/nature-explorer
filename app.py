"""Nature Explorer — Nearby Nature Discovery Platform.

Milestone 2 Streamlit Web Application integrating OpenStreetMap Overpass discovery,
Folium mapping, truthful access evidence evaluation, and North India regional discovery.
"""

from __future__ import annotations

import logging
import streamlit as st
from streamlit_folium import st_folium

from config.settings import (
    DEFAULT_RANKING_MODE,
    ENABLE_HYBRID_SEARCH_ROUTING,
    ENABLE_PRESENTATION_DIVERSITY,
    ENABLE_RELEVANCE_RANKING,
    ENABLE_TOPOGRAPHIC_ELEVATION_BADGES,
)
from config.terrain_tags import (
    TERRAIN_REGISTRY,
    get_terrain_definition,
    list_available_terrains,
)
from models.place import Place, SearchResult
from services.distance import EARTH_RADIUS_KM
from services.geocoding import GeocodingError, resolve_location
from services.hybrid_search import hybrid_search_places
from services.map_builder import (
    ACCESS_BADGE_STYLES,
    TERRAIN_COLORS,
    build_nature_map,
)
from services.overpass_client import (
    OverpassCircuitBreakerError,
    OverpassConnectionError,
    OverpassError,
    OverpassQueryError,
    OverpassRateLimitError,
    OverpassTimeoutError,
)
from services.search import search_places
from services.terrain_elevation import enrich_places_with_topography

logger = logging.getLogger(__name__)

# North India quick presets for discovery convenience
NORTH_INDIA_PRESETS = {
    "Custom Location": "",
    "Chandigarh (Sukhna Lake Basin)": "30.7425, 76.8183",
    "Chandigarh (Sector 17 Center)": "30.7333, 76.7794",
    "Morni Hills, Panchkula (Shivalik Foothills)": "30.7000, 77.0800",
    "Kalka, Haryana (Gateway to Hills)": "30.8350, 76.9350",
    "Shimla, Himachal Pradesh (The Ridge)": "31.1048, 77.1734",
    "Kasauli, Himachal Pradesh": "30.9013, 76.9649",
    "Dharamshala, Himachal Pradesh": "32.2190, 76.3234",
}


def init_session_state() -> None:
    """Initialize persistent Streamlit session state keys."""
    if "search_result" not in st.session_state:
        st.session_state["search_result"] = None
    if "last_query" not in st.session_state:
        st.session_state["last_query"] = None
    if "origin_coords" not in st.session_state:
        st.session_state["origin_coords"] = (30.7333, 76.7794)
    if "origin_label" not in st.session_state:
        st.session_state["origin_label"] = "Chandigarh, India"
    if "search_error" not in st.session_state:
        st.session_state["search_error"] = None
    if "stale_results" not in st.session_state:
        st.session_state["stale_results"] = False
    if "failed_target_label" not in st.session_state:
        st.session_state["failed_target_label"] = None
    if "geometry_probe_results" not in st.session_state:
        st.session_state["geometry_probe_results"] = {}
    if "enable_hybrid_routing" not in st.session_state:
        st.session_state["enable_hybrid_routing"] = ENABLE_HYBRID_SEARCH_ROUTING
    if "enable_topographic_badges" not in st.session_state:
        st.session_state["enable_topographic_badges"] = ENABLE_TOPOGRAPHIC_ELEVATION_BADGES


def render_sidebar() -> None:
    """Render the discovery parameters in the Streamlit sidebar."""
    st.sidebar.header("🌲 Nature Explorer Controls")

    # 1. Preset or custom location selection
    preset_choice = st.sidebar.selectbox(
        "Select a Region Preset:",
        options=list(NORTH_INDIA_PRESETS.keys()),
        index=0,
        help="Quickly choose a verified North India location or choose 'Custom Location' to enter any place name or coordinates.",
    )

    preset_value = NORTH_INDIA_PRESETS[preset_choice]

    # Location input
    location_input = st.sidebar.text_input(
        "Location (Place Name or Lat, Lon):",
        value=preset_value if preset_value else "Chandigarh",
        help="Enter a city/landmark name (e.g., 'Shimla', 'Sukhna Lake') or decimal coordinates (e.g., '30.7333, 76.7794').",
    )

    # 2. Search radius slider (1 to 100 km)
    radius_km = st.sidebar.slider(
        "Search Radius (km):",
        min_value=1.0,
        max_value=100.0,
        value=10.0,
        step=1.0,
        help="Straight-line distance radius. For public Overpass servers, 5–25 km yields the fastest, most reliable results.",
    )

    # 3. Terrain filter multiselect
    all_terrains = list_available_terrains()
    terrain_options = {t.id: f"{t.display_name} ({t.id})" for t in all_terrains}

    default_terrains = ["lakes", "rivers", "forests", "hills_peaks"]

    selected_terrain_ids = st.sidebar.multiselect(
        "Terrain Types to Discover:",
        options=list(terrain_options.keys()),
        default=default_terrains,
        format_func=lambda tid: terrain_options[tid],
        help="Choose one or more natural terrain categories to search for.",
    )

    # 4. Result limit slider
    limit = st.sidebar.slider(
        "Max Results:",
        min_value=10,
        max_value=200,
        value=50,
        step=10,
        help="Limit number of matching places returned to keep map responsive.",
    )

    # 5. Presentation diversity toggle (respects config setting by default)
    enable_diversity = st.sidebar.checkbox(
        "Enable Presentation Diversity",
        value=ENABLE_PRESENTATION_DIVERSITY,
        help="Caps repeated contiguous segments of a single river or forest to promote balanced representation of diverse natural biomes.",
    )

    # 6. Ranking mode selection (defaults to closest-first distance ordering)
    default_idx = 0 if DEFAULT_RANKING_MODE == "closest" else 1
    if ENABLE_RELEVANCE_RANKING:
        default_idx = 1
    ranking_mode_choice = st.sidebar.radio(
        "Ranking Mode:",
        options=["Closest first (Distance)", "Recommended (Multi-factor)"],
        index=default_idx,
        help="• Closest first: Deterministic distance ordering (legacy).\n• Recommended: Evidence-aware ranking balancing proximity, prominence, and verified public access.",
    )
    ranking_mode = "recommended" if "Recommended" in ranking_mode_choice else "closest"
    enable_relevance = (ranking_mode == "recommended")

    # 7. Experimental Controls (Safely gated, default OFF)
    with st.sidebar.expander("🧪 Experimental Features", expanded=False):
        enable_hybrid_routing = st.checkbox(
            "⚡ Regional Offline Acceleration (Hybrid)",
            value=st.session_state.get("enable_hybrid_routing", ENABLE_HYBRID_SEARCH_ROUTING),
            help=(
                "Uses local high-speed SQLite storage (< 15 ms) for locations in the verified North India "
                "pilot area (Chandigarh, Kalka, Morni Hills). Outside coverage, queries automatically "
                "fall back to live OpenStreetMap Overpass search."
            ),
        )
        st.session_state["enable_hybrid_routing"] = enable_hybrid_routing

        enable_topographic_badges = st.checkbox(
            "⛰️ Topographic Elevation & Viewpoint Badges",
            value=st.session_state.get("enable_topographic_badges", ENABLE_TOPOGRAPHIC_ELEVATION_BADGES),
            help=(
                "Enriches summits and hill features with normalized elevations (metres/feet), local "
                "elevation ranking among nearby summits, scenic viewpoint indicators, and mountain hazard safety advisories."
            ),
        )
        st.session_state["enable_topographic_badges"] = enable_topographic_badges

    # 8. Search Button
    search_clicked = st.sidebar.button("🔍 Explore Nearby Nature", type="primary", use_container_width=True)

    st.sidebar.markdown("---")
    st.sidebar.caption(
        "**Data Source:** OpenStreetMap via Overpass API.\n\n"
        "**Geodesic Model:** Haversine formula ($R = 6371\\text{ km}$).\n\n"
        "*Straight-line distance differs from actual road/hiking distances.*"
    )

    if search_clicked:
        execute_search(
            location_input,
            radius_km,
            selected_terrain_ids,
            limit,
            enable_diversity,
            enable_relevance,
            ranking_mode=ranking_mode,
            enable_hybrid_routing=enable_hybrid_routing,
        )


def execute_search(
    location_input: str,
    radius_km: float,
    selected_terrain_ids: list[str],
    limit: int,
    enable_diversity: bool | None = None,
    enable_relevance: bool | None = None,
    ranking_mode: str | None = None,
    enable_hybrid_routing: bool | None = None,
) -> None:
    """Execute geocoding and the headless search service, updating session state."""
    if not selected_terrain_ids:
        st.error("Please select at least one terrain type.")
        return

    # 1. Geocode location input without immediately overwriting origin session state
    lat: float | None = None
    lon: float | None = None
    label: str = location_input

    with st.spinner("Resolving location coordinates..."):
        try:
            lat, lon, label = resolve_location(location_input)
        except GeocodingError as ge:
            err_msg = f"📍 Location Error: {ge}"
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = location_input
            st.error(err_msg)
            return
        except Exception as e:
            err_msg = f"Unexpected error resolving location: {e}"
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = location_input
            st.error(err_msg)
            return

    # 2. Invoke search service
    use_hybrid = (
        ENABLE_HYBRID_SEARCH_ROUTING
        if enable_hybrid_routing is None
        else enable_hybrid_routing
    )

    with st.spinner(f"Discovering nature within {radius_km:.1f} km of {label}..."):
        try:
            if use_hybrid:
                result = hybrid_search_places(
                    latitude=lat,
                    longitude=lon,
                    radius_km=radius_km,
                    terrain_types=selected_terrain_ids,
                    limit=limit,
                    enable_presentation_diversity=enable_diversity,
                    ranking_mode=ranking_mode,
                    enable_hybrid_routing=True,
                )
            else:
                result = search_places(
                    latitude=lat,
                    longitude=lon,
                    radius_km=radius_km,
                    terrain_types=selected_terrain_ids,
                    limit=limit,
                    enable_presentation_diversity=enable_diversity,
                    enable_relevance_ranking=enable_relevance,
                    ranking_mode=ranking_mode,
                )
            # Search succeeded: update origin coordinates and clear stale state
            st.session_state["search_result"] = result
            st.session_state["origin_coords"] = (lat, lon)
            st.session_state["origin_label"] = label
            st.session_state["search_error"] = None
            st.session_state["stale_results"] = False
            st.session_state["failed_target_label"] = None
            st.session_state["geometry_probe_results"] = {}
            st.session_state["last_query"] = {
                "lat": lat,
                "lon": lon,
                "label": label,
                "radius_km": radius_km,
                "terrains": selected_terrain_ids,
            }
        except OverpassTimeoutError:
            err_msg = (
                f"⏱️ **Overpass API Query Timed Out for '{label}'.**\n\n"
                "The public OpenStreetMap server took too long to process this query. "
                "Suggestions to resolve:\n"
                "- **Reduce search radius:** Try 3–5 km instead of larger areas.\n"
                "- **Select fewer terrain types:** Querying 1 or 2 categories (e.g. Lakes or Rivers) is faster.\n"
                "- **Wait and retry:** Public Overpass servers experience temporary load spikes during peak hours."
            )
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = label
            st.error(err_msg)
        except OverpassCircuitBreakerError as cbe:
            err_msg = (
                f"🛡️ **Service Protection Active (Circuit Breaker OPEN).**\n\n"
                f"Recent queries to the upstream OpenStreetMap Overpass servers encountered repeated errors or timeouts. "
                f"To protect public servers and keep the app responsive, upstream queries for '{label}' were temporarily skipped.\n\n"
                f"**Important:** Skipped requests are **not** evidence that your selected location has no natural features. "
                f"Nature Explorer automatically tests server recovery with a single controlled probe once the cooldown period expires. "
                f"Please wait a few moments and click **Explore Nearby Nature** again."
            )
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = label
            st.warning(err_msg)
        except OverpassRateLimitError:
            err_msg = (
                f"🚦 **Overpass API Rate Limit Reached for '{label}'.**\n\n"
                "The public Overpass server is temporarily busy. Please wait a moment before trying again."
            )
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = label
            st.warning(err_msg)
        except OverpassQueryError as qe:
            err_msg = f"Query Error: {qe}"
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = label
            st.error(err_msg)
        except (OverpassConnectionError, OverpassError) as oe:
            err_msg = f"🌐 OpenStreetMap API Error: {oe}"
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = label
            st.error(err_msg)
        except Exception as ex:
            err_msg = f"An unexpected error occurred during discovery: {ex}"
            st.session_state["search_error"] = err_msg
            st.session_state["stale_results"] = st.session_state.get("search_result") is not None
            st.session_state["failed_target_label"] = label
            st.error(err_msg)


def render_header() -> None:
    """Render top application header and nature discovery ethics notice."""
    st.title("🌿 Nature Explorer")
    st.markdown(
        "Discover rivers, streams, lakes, ponds, waterfalls, hill summits, and woodlands "
        "near your location with verifiable OpenStreetMap data."
    )

    with st.expander("ℹ️ Data Honesty, Access Evidence & Spatial Disclaimer", expanded=False):
        st.markdown(
            """
            - **No Fabricated Data:** Nature Explorer never generates fictional visitor reviews, fake scenic ratings, or imaginary trails.
            - **Access Verification:** Having a feature on OpenStreetMap does **not** grant legal right of access. Access tags (`access=yes`, `access=permissive`, `access=private`) are shown transparently. Where absent, access is honestly labeled **Unverified**.
            - **Distance Semantics:** Distances shown are **straight-line ("as the crow flies")**. Physical travel via roads or hiking trails will be longer.
            - **Centroid Coordinates:** For larger features (forests, lakes, river ways), markers represent the geographic **center/representative point**, not a verified entrance or trailhead.
            """
        )


def render_results() -> None:
    """Render the interactive Folium map and place result cards."""
    result: SearchResult | None = st.session_state.get("search_result")
    search_error = st.session_state.get("search_error")
    stale_results = st.session_state.get("stale_results", False)
    failed_target = st.session_state.get("failed_target_label")

    if result is None:
        if not search_error:
            st.info("👈 Choose a location and search radius in the sidebar, then click **Explore Nearby Nature**.")
        return

    origin_coords = st.session_state.get("origin_coords", (30.7333, 76.7794))
    origin_lat, origin_lon = origin_coords
    origin_label = st.session_state.get("origin_label", "Chandigarh, India")
    radius_km = result.radius_km

    # If displaying stale results from a previous search
    if stale_results:
        st.warning(
            f"⚠️ **Notice: Displaying Results from Previous Search**\n\n"
            f"Your latest search for **'{failed_target}'** failed. The metrics, map, and list below "
            f"show verified features from your earlier search around **'{origin_label}'**."
        )
        col_dismiss, _ = st.columns([1, 4])
        if col_dismiss.button("🗑️ Dismiss Stale Results", use_container_width=False):
            st.session_state["search_result"] = None
            st.session_state["stale_results"] = False
            st.session_state["search_error"] = None
            st.rerun()

    # If results are partial from adaptive recovery
    if result.status == "partial":
        partial_msg = (
            "ℹ️ **Partial Results Displayed:** Some selected terrain categories timed out on the upstream server, "
            "but available features for other categories were successfully retrieved and are displayed below."
        )
        for w in result.warnings:
            if "Failed categories" in w:
                partial_msg += f"\n\n- {w}"
        st.info(partial_msg)

    # Metrics row
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Features Found", result.total_found)
    col2.metric("Features Displayed", result.returned_count)
    col3.metric("Search Radius", f"{result.radius_km:.1f} km")
    col4.metric(
        "Query Time" if not stale_results else "Previous Query Time",
        f"{result.execution_time_ms:.0f} ms",
    )

    # Operational diagnostics expander
    if result.telemetry and not stale_results:
        t = result.telemetry
        with st.expander("⚡ Operational Diagnostics & Routing", expanded=False):
            t_col1, t_col2, t_col3, t_col4 = st.columns(4)
            backend_label = t.get("backend_used", "LIVE_OVERPASS")
            t_col1.caption(f"**Backend:** `{backend_label}`")
            t_col2.caption(f"**Cache Status:** `{t.get('cache_status', 'N/A')}`")
            t_col3.caption(f"**Upstream Calls:** `{t.get('upstream_requests', 0)}` (retries: `{t.get('retries', 0)}`)")
            t_col4.caption(f"**Circuit Breaker:** `{t.get('circuit_breaker_state', 'CLOSED')}`")
            if t.get("coverage_status"):
                st.caption(f"**Coverage Status:** `{t.get('coverage_status')}`")
            if t.get("offline_index_status"):
                st.caption(f"**Offline Index:** `{t.get('offline_index_status')}`")
            if t.get("fallback_reason"):
                st.caption(f"**Fallback Reason:** `{t.get('fallback_reason')}`")
            if t.get("planner_reason"):
                st.caption(f"**Planner Decision:** {t.get('planner_reason')}")

    # Map container
    map_title = f"🗺️ Interactive Discovery Map around {origin_label}"
    if stale_results:
        map_title += " *(From Previous Search)*"
    st.subheader(map_title)

    fmap = build_nature_map(
        center_lat=origin_lat,
        center_lon=origin_lon,
        radius_km=radius_km,
        places=result.places,
        center_label=origin_label,
    )

    st_folium(fmap, width="100%", height=500, returned_objects=[])

    # Empty result state
    if result.status == "empty" or not result.places:
        st.warning(
            f"🔍 No matching natural features found within {radius_km:.1f} km of {origin_label}.\n\n"
            "**Suggestions:**\n"
            "- Increase the search radius using the slider in the sidebar.\n"
            "- Select additional terrain categories (e.g. Streams, Ponds, Forests).\n"
            "- Try a location closer to mountainous or rural regions."
        )
        for w in result.warnings:
            if "confirmed within regional database coverage" in w or "outside regional database coverage" in w or "outside regional offline database" in w:
                st.info(f"ℹ️ {w}")
        return

    # Notification for routing caveats
    for w in result.warnings:
        if "outside regional offline database coverage" in w or "Regional offline database is unavailable" in w:
            st.info(f"ℹ️ {w}")
            break

    # Results list / cards
    st.subheader(f"📍 Discovered Nature Features ({result.returned_count})")

    # Presentation diversity status notice
    if getattr(result, "diversity_applied", False) and getattr(result, "deferred_count", 0) > 0:
        st.info(
            f"🎯 **Presentation Diversity Applied:** Showing {result.returned_count} diverse features in the primary view. "
            f"{result.deferred_count} additional verified candidates from well-represented areas/features were deferred "
            f"and remain accessible in the expander below."
        )

    # Sorting options
    is_recommended = getattr(result, "ranking_mode", "closest") == "recommended"
    sort_options = (
        ["Recommended (Relevance Score)", "Distance (Nearest First)", "Name (A to Z)", "Terrain Category"]
        if is_recommended
        else ["Distance (Nearest First)", "Name (A to Z)", "Terrain Category"]
    )

    sort_choice = st.radio(
        "Sort results by:",
        options=sort_options,
        horizontal=True,
    )

    places_to_show = list(result.places)
    if sort_choice == "Recommended (Relevance Score)":
        pass  # Preserves multi-factor relevance ranking order
    elif sort_choice == "Distance (Nearest First)":
        places_to_show.sort(key=lambda p: p.distance_km if p.distance_km is not None else float("inf"))
    elif sort_choice == "Name (A to Z)":
        places_to_show.sort(key=lambda p: p.display_name.lower())
    elif sort_choice == "Terrain Category":
        places_to_show.sort(key=lambda p: (p.terrain_category, p.distance_km or 0))

    # Topographic presentation profiles (if feature is enabled)
    enable_topo = st.session_state.get(
        "enable_topographic_badges", ENABLE_TOPOGRAPHIC_ELEVATION_BADGES
    )
    topo_pres = enrich_places_with_topography(places_to_show) if enable_topo else {}

    # Grid display
    for place in places_to_show:
        with st.container(border=True):
            col_main, col_meta = st.columns([3, 2])

            with col_main:
                terrain_def = get_terrain_definition(place.terrain_category)
                t_label = terrain_def.display_name if terrain_def else place.terrain_category.capitalize()

                st.markdown(f"### {place.display_name}")
                st.caption(f"**Category:** {t_label} | **OSM Entity:** `{place.id}`")

                # Coordinate and distance
                dist_text = place.distance_display or place.format_distance_display(result.radius_km)
                st.write(f"📏 **Distance:** {dist_text}")
                st.write(f"🌐 **Representative Coordinates:** `{place.latitude:.5f}, {place.longitude:.5f}`")

                # Topographic elevation & viewpoint presentation
                if topo_pres and place.id in topo_pres:
                    pres = topo_pres[place.id]
                    if pres.should_render:
                        st.markdown("---")
                        if pres.category_badge:
                            st.markdown(f"**Topographic Scale:** `{pres.category_badge}`")
                        if pres.elevation_display:
                            st.write(f"⛰️ **Elevation:** {pres.elevation_display} *({pres.elevation_provenance})*")
                        if pres.local_rank_display:
                            st.write(f"📊 **Local Rank:** {pres.local_rank_display}")
                        if pres.relative_relief_display:
                            st.caption(f"↕️ {pres.relative_relief_display}")
                        if pres.viewpoint_badge:
                            st.markdown(f"**Viewpoint:** `{pres.viewpoint_badge}` — *{pres.viewpoint_evidence}*")
                        st.caption(f"⚠️ *{pres.safety_advisory}*")

            with col_meta:
                # Access badge
                bg_color, badge_text = ACCESS_BADGE_STYLES.get(
                    place.access_status, ("#6c757d", "Access Unverified")
                )

                st.markdown(
                    f"<div style='margin-bottom:8px;'>"
                    f"<strong>Access Status:</strong> "
                    f"<span style='background-color:{bg_color}; color:white; padding:3px 8px; border-radius:4px; font-size:12px; font-weight:600;'>"
                    f"{badge_text}"
                    f"</span>"
                    f"</div>",
                    unsafe_allow_html=True,
                )

                if place.access_status == "unknown":
                    st.caption("⚠️ *Legal access and safety conditions are unverified in OpenStreetMap.*")
                else:
                    st.caption(f"ℹ️ Evidence: {place.access_evidence}")

                # External links
                osm_url = place.source_url
                gmaps_url = f"https://www.google.com/maps/search/?api=1&query={place.latitude:.6f},{place.longitude:.6f}"

                st.markdown(
                    f"[🔗 View on OpenStreetMap]({osm_url}) &nbsp;|&nbsp; [🗺️ Open in Google Maps]({gmaps_url})"
                )

    # Deferred Candidates Expander (preserves full candidate collection access)
    if getattr(result, "diversity_applied", False) and getattr(result, "deferred_places", None):
        with st.expander(
            f"📦 View {result.deferred_count} Additional Candidates (Deferred for Diversity)",
            expanded=False,
        ):
            st.caption(
                "These candidates are verified OpenStreetMap natural features located within your search radius. "
                "They were deferred from the primary list solely to ensure a diverse distribution of natural biomes "
                "and are not duplicates."
            )
            for place in result.deferred_places:
                with st.container(border=True):
                    col_main, col_meta = st.columns([3, 2])
                    with col_main:
                        terrain_def = get_terrain_definition(place.terrain_category)
                        t_label = terrain_def.display_name if terrain_def else place.terrain_category.capitalize()
                        st.markdown(f"#### {place.display_name}")
                        st.caption(f"**Category:** {t_label} | **OSM Entity:** `{place.id}`")
                        dist_text = place.distance_display or place.format_distance_display(result.radius_km)
                        st.write(f"📏 **Distance:** {dist_text}")
                    with col_meta:
                        osm_url = place.source_url
                        gmaps_url = f"https://www.google.com/maps/search/?api=1&query={place.latitude:.6f},{place.longitude:.6f}"
                        st.markdown(f"[🔗 View on OpenStreetMap]({osm_url}) | [🗺️ Google Maps]({gmaps_url})")

    # Ineligible Candidates Expander (quarantined hazards, restricted areas, utility ditches)
    if getattr(result, "ineligible_count", 0) > 0 and getattr(result, "ineligible_places", None):
        with st.expander(
            f"🚫 View {result.ineligible_count} Quarantined Candidates (Ineligible for Nature Recommendation)",
            expanded=False,
        ):
            st.caption(
                "These features were identified during search but filtered from recommendations "
                "due to access restrictions (private/military), industrial utility status (wastewater/drainage), "
                "or physical hazards (active quarries)."
            )
            for place in result.ineligible_places:
                with st.container(border=True):
                    col_main, col_meta = st.columns([3, 2])
                    with col_main:
                        terrain_def = get_terrain_definition(place.terrain_category)
                        t_label = terrain_def.display_name if terrain_def else place.terrain_category.capitalize()
                        st.markdown(f"#### {place.display_name}")
                        st.caption(f"**Category:** {t_label} | **OSM Entity:** `{place.id}`")
                        dist_text = place.distance_display or place.format_distance_display(result.radius_km)
                        st.write(f"📏 **Distance:** {dist_text}")
                    with col_meta:
                        osm_url = place.source_url
                        gmaps_url = f"https://www.google.com/maps/search/?api=1&query={place.latitude:.6f},{place.longitude:.6f}"
                        st.markdown(f"[🔗 View on OpenStreetMap]({osm_url}) | [🗺️ Google Maps]({gmaps_url})")
                    with col_meta:
                        osm_url = place.source_url
                        gmaps_url = f"https://www.google.com/maps/search/?api=1&query={place.latitude:.6f},{place.longitude:.6f}"
                        st.markdown(f"[🔗 View on OpenStreetMap]({osm_url}) | [🗺️ Google Maps]({gmaps_url})")

    # Uncertain Candidates Expander (cache superset or boundary uncertainty needing verification)
    if getattr(result, "uncertain_count", 0) > 0 and getattr(result, "uncertain_places", None):
        with st.expander(
            f"⚠️ View {result.uncertain_count} Uncertain Candidates (Cache Radius / Boundary Verification Needed)",
            expanded=False,
        ):
            st.caption(
                "These features were identified from wider-radius cached searches or have bounding boxes "
                "intersecting the search perimeter while their representative points lie outside. "
                "A fresh upstream query with exact radius is required to confirm geometry intersection."
            )
            for place in result.uncertain_places:
                with st.container(border=True):
                    col_main, col_meta = st.columns([3, 2])
                    with col_main:
                        terrain_def = get_terrain_definition(place.terrain_category)
                        t_label = terrain_def.display_name if terrain_def else place.terrain_category.capitalize()
                        st.markdown(f"#### {place.display_name}")
                        st.caption(f"**Category:** {t_label} | **OSM Entity:** `{place.id}`")
                        dist_text = place.distance_display or place.format_distance_display(result.radius_km)
                        st.write(f"📏 **Distance:** {dist_text}")

                        # On-demand single-element geometry resolution action (Decision A)
                        probe_results = st.session_state.get("geometry_probe_results", {})
                        probe_res = probe_results.get(place.id)
                        if probe_res is None:
                            if st.button(
                                "🔍 Verify Exact Geometry",
                                key=f"probe_{place.id}",
                                help="Executes a safe single-element query to verify whether this feature enters your search radius.",
                            ):
                                with st.spinner("Checking feature geometry..."):
                                    from services.geometry_resolver import resolve_uncertain_candidate
                                    q_lat, q_lon = result.query_center
                                    res_p = resolve_uncertain_candidate(
                                        osm_type=place.osm_type,
                                        osm_id=place.osm_id,
                                        query_lat=q_lat,
                                        query_lon=q_lon,
                                        radius_km=result.radius_km,
                                        bounds=place.bounds,
                                    )
                                    if "geometry_probe_results" not in st.session_state:
                                        st.session_state["geometry_probe_results"] = {}
                                    st.session_state["geometry_probe_results"][place.id] = res_p.to_dict()
                                    st.rerun()
                        else:
                            outcome = probe_res.get("outcome")
                            expl = probe_res.get("explanation", "")
                            if outcome == "RESOLVED_INSIDE":
                                st.success(f"✅ **Verified Inside:** {expl}")
                            elif outcome == "RESOLVED_OUTSIDE":
                                st.warning(f"ℹ️ **Verified Outside:** {expl}")
                            elif outcome == "CIRCUIT_OPEN":
                                st.warning(f"🛡️ **Service Protection:** {expl}")
                            elif outcome == "DECLINED_COMPLEXITY":
                                st.info(f"📐 **Complex Relation:** {expl}")
                            else:
                                st.error(f"⚠️ **Inconclusive Probe:** {expl}")
                    with col_meta:
                        osm_url = place.source_url
                        gmaps_url = f"https://www.google.com/maps/search/?api=1&query={place.latitude:.6f},{place.longitude:.6f}"
                        st.markdown(f"[🔗 View on OpenStreetMap]({osm_url}) | [🗺️ Google Maps]({gmaps_url})")


def main() -> None:
    """Main application entry point."""
    st.set_page_config(
        page_title="Nature Explorer — Discover Nearby Nature",
        page_icon="🌿",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    init_session_state()
    render_sidebar()
    render_header()
    render_results()


if __name__ == "__main__":
    main()
