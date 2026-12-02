"""Unit tests for geographic distance calculations and radius filtering."""

import math
import pytest

from services.distance import (
    EARTH_RADIUS_KM,
    calculate_haversine_distance,
    is_within_radius,
    validate_coordinates,
)


def test_validate_coordinates_valid():
    """Verify standard legal coordinates pass validation without error."""
    validate_coordinates(0.0, 0.0)
    validate_coordinates(30.7333, 76.7794)  # Chandigarh
    validate_coordinates(-90.0, -180.0)
    validate_coordinates(90.0, 180.0)


@pytest.mark.parametrize(
    "lat,lon,expected_error",
    [
        (91.0, 0.0, "Latitude 91.0 is outside valid range"),
        (-91.0, 0.0, "Latitude -91.0 is outside valid range"),
        (0.0, 181.0, "Longitude 181.0 is outside valid range"),
        (0.0, -181.0, "Longitude -181.0 is outside valid range"),
        (float("nan"), 0.0, "Coordinates must be finite"),
        (0.0, float("inf"), "Coordinates must be finite"),
    ],
)
def test_validate_coordinates_out_of_bounds(lat, lon, expected_error):
    """Test out-of-bound or non-finite coordinates raise ValueError."""
    with pytest.raises(ValueError, match=expected_error):
        validate_coordinates(lat, lon)


def test_validate_coordinates_type_error():
    """Test non-numeric coordinates raise TypeError."""
    with pytest.raises(TypeError, match="Coordinates must be numeric"):
        validate_coordinates("30.7333", 76.7794)  # type: ignore

    with pytest.raises(TypeError, match="Coordinates must be numeric"):
        validate_coordinates(30.7333, None)  # type: ignore


def test_identical_coordinates_return_zero():
    """Identical coordinates must return exactly 0.0 km."""
    dist = calculate_haversine_distance(30.7333, 76.7794, 30.7333, 76.7794)
    assert dist == 0.0


def test_symmetric_distances():
    """Distance from A to B must equal distance from B to A within floating tolerance."""
    p1 = (30.7333, 76.7794)  # Chandigarh
    p2 = (31.1048, 77.1734)  # Shimla

    d1 = calculate_haversine_distance(p1[0], p1[1], p2[0], p2[1])
    d2 = calculate_haversine_distance(p2[0], p2[1], p1[0], p1[1])

    assert d1 == pytest.approx(d2, rel=1e-9)
    # Chandigarh to Shimla straight line is approx 55-60 km
    assert 50.0 < d1 < 65.0


def test_known_reference_distance_chandigarh_to_delhi():
    """Verify distance calculation against known geodesic benchmark.

    Chandigarh (30.7333, 76.7794) to New Delhi (28.6139, 77.2090):
    Great-circle straight-line distance is approximately 238-245 km.
    """
    chd_lat, chd_lon = 30.7333, 76.7794
    del_lat, del_lon = 28.6139, 77.2090

    dist = calculate_haversine_distance(chd_lat, chd_lon, del_lat, del_lon)
    assert 235.0 < dist < 250.0


def test_antipodal_points_clamping():
    """Antipodal points (opposite sides of the globe) should not produce math domain errors."""
    lat1, lon1 = 0.0, 0.0
    lat2, lon2 = 0.0, 180.0

    dist = calculate_haversine_distance(lat1, lon1, lat2, lon2)
    expected_half_circ = math.pi * EARTH_RADIUS_KM
    assert dist == pytest.approx(expected_half_circ, rel=1e-4)


def test_is_within_radius_inclusive_boundary():
    """Verify is_within_radius behaves as distance <= radius."""
    center_lat, center_lon = 30.7333, 76.7794
    target_lat, target_lon = 30.7425, 76.8183  # Sukhna Lake (~3.9 km)

    dist = calculate_haversine_distance(center_lat, center_lon, target_lat, target_lon)

    # Within larger radius
    assert is_within_radius(center_lat, center_lon, target_lat, target_lon, radius_km=5.0) is True

    # Exact boundary condition (inclusive)
    assert is_within_radius(center_lat, center_lon, target_lat, target_lon, radius_km=dist) is True

    # Outside smaller radius
    assert is_within_radius(center_lat, center_lon, target_lat, target_lon, radius_km=dist - 0.1) is False


def test_is_within_radius_negative_or_zero_radius():
    """Radius <= 0 must raise ValueError."""
    with pytest.raises(ValueError, match="Radius must be strictly positive"):
        is_within_radius(30.0, 76.0, 30.1, 76.1, radius_km=0.0)

    with pytest.raises(ValueError, match="Radius must be strictly positive"):
        is_within_radius(30.0, 76.0, 30.1, 76.1, radius_km=-5.0)
