"""Lightweight coordinate validation and constants.

This module is intentionally dependency-free (standard library only) so that
domain models and services can validate coordinates without creating circular
package dependencies between models and services.
"""

from __future__ import annotations

import math

# Coordinate boundary constraints
MIN_LATITUDE: float = -90.0
MAX_LATITUDE: float = 90.0
MIN_LONGITUDE: float = -180.0
MAX_LONGITUDE: float = 180.0


def validate_coordinates(latitude: float, longitude: float) -> None:
    """Validate latitude and longitude values.

    Args:
        latitude: Latitude in decimal degrees [-90.0, 90.0].
        longitude: Longitude in decimal degrees [-180.0, 180.0].

    Raises:
        TypeError: If coordinates are not numeric.
        ValueError: If coordinates are non-finite (NaN, Inf) or outside legal bounds.
    """
    if not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float)):
        raise TypeError(
            f"Coordinates must be numeric, received lat={type(latitude).__name__}, "
            f"lon={type(longitude).__name__}"
        )

    if not math.isfinite(latitude) or not math.isfinite(longitude):
        raise ValueError(f"Coordinates must be finite numbers: lat={latitude}, lon={longitude}")

    if not (MIN_LATITUDE <= latitude <= MAX_LATITUDE):
        raise ValueError(
            f"Latitude {latitude} is outside valid range [{MIN_LATITUDE}, {MAX_LATITUDE}]"
        )

    if not (MIN_LONGITUDE <= longitude <= MAX_LONGITUDE):
        raise ValueError(
            f"Longitude {longitude} is outside valid range [{MIN_LONGITUDE}, {MAX_LONGITUDE}]"
        )
