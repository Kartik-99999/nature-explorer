"""Folium interactive map builder for Nature Explorer.

This module provides pure rendering logic for mapping geographic discovery origins,
search radii circles, and discovered nature features with informative popups,
honest coordinate notices, and explicit access evidence badges.
"""

from __future__ import annotations

import html
from typing import Dict, Optional, Sequence, Tuple

import folium
from branca.element import Element

from config.terrain_tags import get_terrain_definition
from models.place import Place

# Color palette mapped by terrain type for visual clarity
TERRAIN_COLORS: Dict[str, str] = {
    "rivers": "blue",
    "streams": "cadetblue",
    "lakes": "darkblue",
    "ponds": "lightblue",
    "waterfalls": "darkpurple",
    "hills_peaks": "orange",
    "forests": "green",
    "beaches": "purple",
}

TERRAIN_ICONS: Dict[str, str] = {
    "rivers": "tint",
    "streams": "tint",
    "lakes": "info-sign",
    "ponds": "tint",
    "waterfalls": "arrow-down",
    "hills_peaks": "flag",
    "forests": "tree-conifer",
    "beaches": "tag",
}

ACCESS_BADGE_STYLES: Dict[str, Tuple[str, str]] = {
    # status: (background_color, text_label)
    "public": ("#28a745", "Public Access"),
    "permissive": ("#fd7e14", "Permissive Access"),
    "restricted": ("#dc3545", "Restricted Access"),
    "unknown": ("#6c757d", "Access Unverified"),
}


def create_feature_popup_html(place: Place) -> str:
    """Generate safe, styled HTML popup content for a Place marker.

    Includes feature name, terrain type, straight-line distance, access status
    with supporting evidence, representative coordinate notice, and OSM source link.
    """
    safe_name = html.escape(place.display_name)
    terrain_def = get_terrain_definition(place.terrain_category)
    terrain_name = html.escape(terrain_def.display_name if terrain_def else place.terrain_category.capitalize())

    bg_color, badge_text = ACCESS_BADGE_STYLES.get(
        place.access_status, ("#6c757d", "Access Unverified")
    )
    safe_evidence = html.escape(place.access_evidence or "No access tags recorded")

    dist_str = f"{place.distance_km:.2f} km" if place.distance_km is not None else "N/A"

    return f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; font-size: 13px; line-height: 1.4; min-width: 210px; max-width: 280px; padding: 2px;">
        <h4 style="margin: 0 0 4px 0; font-size: 14px; font-weight: 600; color: #1e293b;">{safe_name}</h4>
        <div style="margin-bottom: 6px;">
            <span style="background: #e2e8f0; color: #334155; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 500;">
                {terrain_name}
            </span>
            <span style="background: {bg_color}; color: white; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 500; margin-left: 4px;">
                {badge_text}
            </span>
        </div>
        <p style="margin: 4px 0; color: #475569; font-size: 12px;">
            <strong>Straight-line Distance:</strong> {dist_str}<br>
            <strong>Access Evidence:</strong> {safe_evidence}
        </p>
        <p style="margin: 4px 0; font-size: 11px; color: #64748b; font-style: italic;">
            * Representative center point; physical extent may vary. Legal access and safety are unverified.
        </p>
        <div style="margin-top: 8px; padding-top: 6px; border-top: 1px solid #cbd5e1; font-size: 12px;">
            <a href="{html.escape(place.source_url)}" target="_blank" rel="noopener noreferrer" style="color: #0284c7; text-decoration: none; font-weight: 500;">
                View on OpenStreetMap ↗
            </a>
            &nbsp;|&nbsp;
            <a href="https://www.google.com/maps/search/?api=1&query={place.latitude:.6f},{place.longitude:.6f}" target="_blank" rel="noopener noreferrer" style="color: #0284c7; text-decoration: none; font-weight: 500;">
                Google Maps ↗
            </a>
        </div>
    </div>
    """


def build_nature_map(
    center_lat: float,
    center_lon: float,
    radius_km: float,
    places: Sequence[Place] = (),
    center_label: str = "Search Center",
    zoom_start: Optional[int] = None,
) -> folium.Map:
    """Construct an interactive Folium map representing search center, radius circle, and features.

    Args:
        center_lat: Origin latitude.
        center_lon: Origin longitude.
        radius_km: Search radius in kilometres.
        places: Sequence of Place objects to display.
        center_label: Label for origin marker.
        zoom_start: Optional initial map zoom level (auto-calculated from radius if omitted).

    Returns:
        Configured folium.Map instance.
    """
    # Heuristic zoom level based on radius
    if zoom_start is None:
        if radius_km <= 3:
            zoom_start = 14
        elif radius_km <= 7:
            zoom_start = 13
        elif radius_km <= 15:
            zoom_start = 11
        elif radius_km <= 35:
            zoom_start = 10
        elif radius_km <= 70:
            zoom_start = 9
        else:
            zoom_start = 8

    # Create base map
    fmap = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=zoom_start,
        tiles="OpenStreetMap",
        control_scale=True,
    )

    # 1. Search Radius Circle
    folium.Circle(
        location=[center_lat, center_lon],
        radius=radius_km * 1000.0,  # convert km to meters
        color="#2563eb",
        fill=True,
        fill_color="#3b82f6",
        fill_opacity=0.08,
        weight=2,
        tooltip=f"Search Radius: {radius_km:.1f} km",
    ).add_to(fmap)

    # 2. Search Origin Marker
    folium.Marker(
        location=[center_lat, center_lon],
        tooltip=f"Origin: {html.escape(center_label)}",
        popup=folium.Popup(
            f"<strong>{html.escape(center_label)}</strong><br>"
            f"Coordinates: {center_lat:.4f}, {center_lon:.4f}<br>"
            f"Radius: {radius_km:.1f} km",
            max_width=250,
        ),
        icon=folium.Icon(color="red", icon="crosshairs", prefix="fa"),
    ).add_to(fmap)

    # 3. Discovered Place Markers
    for place in places:
        color = TERRAIN_COLORS.get(place.terrain_category, "gray")
        icon_name = TERRAIN_ICONS.get(place.terrain_category, "info-sign")

        dist_label = f" ({place.distance_km:.1f} km)" if place.distance_km is not None else ""
        tooltip_text = f"{place.display_name}{dist_label}"

        popup_html = create_feature_popup_html(place)

        folium.Marker(
            location=[place.latitude, place.longitude],
            tooltip=html.escape(tooltip_text),
            popup=folium.Popup(popup_html, max_width=300),
            icon=folium.Icon(color=color, icon=icon_name),
        ).add_to(fmap)

    return fmap
