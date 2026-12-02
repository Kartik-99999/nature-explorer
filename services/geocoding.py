"""Geocoding service for Nature Explorer.

This module resolves user location inputs—either direct coordinate strings
(e.g., '30.7333, 76.7794') or place names (e.g., 'Chandigarh', 'Shimla')—into
validated (latitude, longitude) coordinates.

To respect OpenStreetMap Nominatim usage policies:
1. Coordinates are detected and parsed first to avoid unnecessary network queries.
2. An in-memory cache prevents redundant lookups.
3. Requests use an identifiable User-Agent and bounded timeouts.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, Optional, Tuple

import requests

from services.distance import validate_coordinates

logger = logging.getLogger(__name__)

NOMINATIM_ENDPOINT: str = "https://nominatim.openstreetmap.org/search"
DEFAULT_USER_AGENT: str = "NatureExplorer/0.2.0 (+https://github.com/nature-explorer)"
DEFAULT_GEOCODE_TIMEOUT: int = 5

# Coordinate regex matching patterns like:
# "30.7333, 76.7794", "30.7333, -76.7794", "30.7333N, 76.7794E", "(30.7333, 76.7794)"
COORD_PATTERN = re.compile(
    r"^\s*\(?\s*([+-]?\d+(?:\.\d+)?)\s*([NSEWnsew]?)\s*[,;\s]\s*([+-]?\d+(?:\.\d+)?)\s*([NSEWnsew]?)\s*\)?\s*$"
)

# In-memory cache for resolved place names
_GEOCODE_CACHE: Dict[str, Tuple[float, float, str]] = {}


class GeocodingError(Exception):
    """Raised when location string cannot be resolved to coordinates."""


def parse_coordinate_string(text: str) -> Optional[Tuple[float, float]]:
    """Attempt to parse a direct coordinate string into (latitude, longitude).

    Supports formats:
    - "30.7333, 76.7794"
    - "30.7333, -76.7794"
    - "30.7333 N, 76.7794 E"
    - "(30.7333, 76.7794)"

    Returns:
        (latitude, longitude) tuple if parsed and valid, else None.
    """
    if not text or not text.strip():
        return None

    match = COORD_PATTERN.match(text.strip())
    if not match:
        return None

    val1_str, dir1, val2_str, dir2 = match.groups()

    try:
        val1 = float(val1_str)
        val2 = float(val2_str)
    except ValueError:
        return None

    # Handle directional suffixes if present
    dir1 = dir1.upper() if dir1 else ""
    dir2 = dir2.upper() if dir2 else ""

    if dir1 == "S":
        val1 = -abs(val1)
    elif dir1 == "N":
        val1 = abs(val1)

    if dir2 == "W":
        val2 = -abs(val2)
    elif dir2 == "E":
        val2 = abs(val2)

    # Check which is lat and which is lon if letters are used
    if dir1 in ("E", "W") and dir2 in ("N", "S"):
        # Swapped order: lon, lat
        lat, lon = val2, val1
    else:
        lat, lon = val1, val2

    try:
        validate_coordinates(lat, lon)
        return lat, lon
    except (ValueError, TypeError):
        return None


def resolve_location(
    location_input: str,
    session: Optional[requests.Session] = None,
    timeout: int = DEFAULT_GEOCODE_TIMEOUT,
    user_agent: str = DEFAULT_USER_AGENT,
) -> Tuple[float, float, str]:
    """Resolve a user-provided location string into latitude, longitude, and a display label.

    First attempts to parse direct coordinates. If that fails, queries the OpenStreetMap
    Nominatim API with caching.

    Args:
        location_input: Coordinate string or place name.
        session: Optional requests.Session instance.
        timeout: HTTP timeout in seconds.
        user_agent: User-Agent string sent to Nominatim.

    Returns:
        Tuple of (latitude, longitude, display_label).

    Raises:
        GeocodingError: If the location is invalid, empty, or cannot be resolved.
    """
    cleaned = (location_input or "").strip()
    if not cleaned:
        raise GeocodingError("Please provide a location name or coordinates.")

    # 1. Direct coordinate parsing
    coords = parse_coordinate_string(cleaned)
    if coords:
        lat, lon = coords
        label = f"Coordinates ({lat:.4f}, {lon:.4f})"
        return lat, lon, label

    # 2. Check in-memory cache
    cache_key = cleaned.lower()
    if cache_key in _GEOCODE_CACHE:
        return _GEOCODE_CACHE[cache_key]

    # 3. Query OpenStreetMap Nominatim
    http = session or requests.Session()
    headers = {
        "User-Agent": user_agent,
        "Accept": "application/json",
    }
    params = {
        "q": cleaned,
        "format": "json",
        "limit": 1,
        "addressdetails": 1,
    }

    try:
        response = http.get(
            NOMINATIM_ENDPOINT,
            params=params,
            headers=headers,
            timeout=timeout,
        )
        if response.status_code == 429:
            raise GeocodingError("Nominatim rate limit reached. Please enter coordinates manually.")
        if response.status_code != 200:
            raise GeocodingError(
                f"Geocoding service returned HTTP {response.status_code}. "
                "Please enter coordinates manually (e.g., '30.7333, 76.7794')."
            )

        data = response.json()
        if not data or not isinstance(data, list) or len(data) == 0:
            raise GeocodingError(
                f"Could not find coordinates for '{cleaned}'. "
                "Try entering latitude and longitude directly (e.g., '30.7333, 76.7794')."
            )

        top_match = data[0]
        lat = float(top_match["lat"])
        lon = float(top_match["lon"])
        validate_coordinates(lat, lon)

        display_name = top_match.get("display_name", cleaned)
        # Store in cache
        _GEOCODE_CACHE[cache_key] = (lat, lon, display_name)
        return lat, lon, display_name

    except requests.exceptions.Timeout as err:
        raise GeocodingError(
            "Geocoding service timed out. Please enter coordinates manually."
        ) from err
    except requests.exceptions.ConnectionError as err:
        raise GeocodingError(
            "Unable to connect to geocoding service. Please enter coordinates manually."
        ) from err
    except (KeyError, ValueError, TypeError) as err:
        raise GeocodingError(
            f"Failed to parse geocoding response: {err}. Please enter coordinates manually."
        ) from err


def clear_geocode_cache() -> None:
    """Clear the in-memory geocoding cache."""
    _GEOCODE_CACHE.clear()
