"""Unit and integration tests for the Nature Explorer reference-location dataset.

Tests cover:
- Dataset file presence and schema integrity.
- Preservation of all 6 required institutions.
- Capacity enforcement (target capacity 10, 4 remaining slots, no fabricated entries).
- Coordinate honesty (no fabricated coordinates; unresolved vs geocoded separation).
- Natural feature isolation (institutions are never natural features or access evidence).
- Address resolution and geocoding consistency.
- Map centering using reference coordinates.
- Haversine distance and radius calculations with reference points.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from models.reference_location import (
    MAX_DATASET_CAPACITY,
    ReferenceDataset,
    ReferenceLocation,
)
from services.distance import calculate_haversine_distance, is_within_radius
from services.geocoding import GeocodingError
from services.map_builder import build_nature_map
from services.reference_data import (
    DEFAULT_REFERENCE_DATASET_PATH,
    calculate_reference_distance,
    find_references_within_radius,
    get_reference_location,
    load_reference_dataset,
    resolve_reference_coordinates,
    save_reference_dataset,
)

EXPECTED_INSTITUTION_NAMES = [
    "FTR HQ BSF Jammu, Paloura Camp",
    "Dass & Brown World School",
    "Delhi Public School, Ferozepur",
    "Shaheed Bhagat Singh State University",
    "Chandigarh University",
    "The NorthCap University",
]


def test_reference_dataset_file_exists():
    """Reference location JSON dataset must exist at the expected path."""
    assert DEFAULT_REFERENCE_DATASET_PATH.exists()
    assert DEFAULT_REFERENCE_DATASET_PATH.is_file()


def test_reference_dataset_loads_and_matches_schema():
    """Verify loading dataset produces a valid ReferenceDataset instance."""
    dataset = load_reference_dataset()

    assert dataset.schema_version == "1.0.0"
    assert dataset.dataset_purpose == "test_reference_points"
    assert "institutions, NOT natural features" in dataset.disclaimer
    assert dataset.target_capacity == MAX_DATASET_CAPACITY
    assert dataset.target_capacity == 10
    assert dataset.current_count == 6
    assert dataset.remaining_capacity == 4


def test_reference_dataset_contains_all_six_institutions():
    """Dataset must contain all six required institutions with exact names and published addresses."""
    dataset = load_reference_dataset()
    names = [loc.name for loc in dataset.locations]

    for expected_name in EXPECTED_INSTITUTION_NAMES:
        assert expected_name in names, f"Missing required institution: '{expected_name}'"

    # Verify specific published addresses match specifications
    bsf = dataset.get_by_name("FTR HQ BSF Jammu, Paloura Camp")
    assert bsf is not None
    assert "Paloura Camp, Jammu, J&K 181124" in bsf.published_address
    assert bsf.city_area == "Jammu, Jammu & Kashmir"
    assert bsf.source_url.startswith("https://")

    dbs = dataset.get_by_name("Dass & Brown World School")
    assert dbs is not None
    assert "Basti Sunwan, Hussainiwala Border Road, Ferozepur, Punjab" in dbs.published_address
    assert dbs.city_area == "Ferozepur, Punjab"

    dps = dataset.get_by_name("Delhi Public School, Ferozepur")
    assert dps is not None
    assert "Nurpur Sethan, Faridkot Road, Ferozepur, Punjab" in dps.published_address
    assert dps.city_area == "Ferozepur, Punjab"

    sbssu = dataset.get_by_name("Shaheed Bhagat Singh State University")
    assert sbssu is not None
    assert "NH-05, Moga Road, Ferozepur, Punjab 152004" in sbssu.published_address
    assert sbssu.city_area == "Ferozepur, Punjab"

    cu = dataset.get_by_name("Chandigarh University")
    assert cu is not None
    assert "Gharuan, Mohali, Punjab" in cu.published_address
    assert cu.city_area == "Mohali, Punjab"

    ncu = dataset.get_by_name("The NorthCap University")
    assert ncu is not None
    assert "HUDA, Sector 23-A, Gurugram, Haryana 122017" in ncu.published_address
    assert ncu.city_area == "Gurugram, Haryana"


def test_reference_dataset_coordinate_honesty():
    """Verify that coordinates are not fabricated and provenance is preserved."""
    dataset = load_reference_dataset()

    # 4 institutions whose exact campus coordinates could not be verified in Nominatim
    # must remain unresolved with None coordinates
    unresolved_names = [
        "FTR HQ BSF Jammu, Paloura Camp",
        "Dass & Brown World School",
        "Delhi Public School, Ferozepur",
        "Shaheed Bhagat Singh State University",
    ]
    for name in unresolved_names:
        loc = dataset.get_by_name(name)
        assert loc is not None
        assert loc.coordinates is None, f"{name} must not have fabricated coordinates"
        assert loc.coordinate_status == "unresolved"
        assert loc.coordinate_source is None

    # 2 institutions whose coordinates were resolved via Nominatim
    geocoded_names = ["Chandigarh University", "The NorthCap University"]
    for name in geocoded_names:
        loc = dataset.get_by_name(name)
        assert loc is not None
        assert loc.coordinates is not None
        assert loc.coordinate_status == "geocoded"
        assert loc.coordinate_source == "nominatim_osm"
        lat, lon = loc.coordinates
        assert -90.0 <= lat <= 90.0
        assert -180.0 <= lon <= 180.0


def test_reference_locations_never_treated_as_natural_features():
    """Reference locations must strictly have is_natural_feature=False."""
    dataset = load_reference_dataset()

    for loc in dataset.locations:
        assert loc.is_natural_feature is False
        assert loc.category == "institution"

    # Attempting to construct a ReferenceLocation with is_natural_feature=True must fail
    with pytest.raises(ValueError, match="cannot be classified as a natural feature"):
        ReferenceLocation(
            id="test-invalid",
            name="Invalid Nature Institution",
            published_address="123 Road",
            city_area="Test Area",
            source_url="https://example.com",
            verification_timestamp="2026-10-25T00:00:00Z",
            verification_status="verified",
            is_natural_feature=True,
        )


def test_reference_location_validation_rules():
    """Verify strict validation of mandatory fields, URLs, and timestamps."""
    valid_kwargs = {
        "id": "ref-999",
        "name": "Test College",
        "published_address": "Campus Road",
        "city_area": "Test City",
        "source_url": "https://college.edu",
        "verification_timestamp": "2026-10-25T00:00:00+00:00",
        "verification_status": "address_verified",
    }

    # Empty name raises
    with pytest.raises(ValueError, match="name cannot be empty"):
        ReferenceLocation(**{**valid_kwargs, "name": ""})

    # Invalid URL raises
    with pytest.raises(ValueError, match="valid HTTP"):
        ReferenceLocation(**{**valid_kwargs, "source_url": "ftp://college.edu"})

    # Invalid timestamp raises
    with pytest.raises(ValueError, match="verification_timestamp"):
        ReferenceLocation(**{**valid_kwargs, "verification_timestamp": "invalid-date"})

    # Coordinates present without source raises
    with pytest.raises(ValueError, match="coordinate_source must be specified"):
        ReferenceLocation(
            **{
                **valid_kwargs,
                "coordinates": (30.0, 76.0),
                "coordinate_status": "geocoded",
                "coordinate_source": None,
            }
        )

    # Coordinates present with 'unresolved' status raises
    with pytest.raises(ValueError, match="coordinate_status must be 'geocoded'"):
        ReferenceLocation(
            **{
                **valid_kwargs,
                "coordinates": (30.0, 76.0),
                "coordinate_status": "unresolved",
                "coordinate_source": "nominatim_osm",
            }
        )


def test_dataset_capacity_enforcement_and_expansion_readiness():
    """Dataset accommodates up to 4 additional locations, rejecting additions beyond 10."""
    dataset = load_reference_dataset()
    assert dataset.current_count == 6
    assert dataset.remaining_capacity == 4

    # Add 4 valid test institutions (filling slots 7, 8, 9, 10)
    for i in range(7, 11):
        loc = ReferenceLocation(
            id=f"ref-00{i}" if i < 10 else f"ref-0{i}",
            name=f"Future Test Institution {i}",
            published_address=f"Sector {i}, Knowledge Park",
            city_area="Punjab",
            source_url="https://example.edu",
            verification_timestamp="2026-10-25T00:00:00+00:00",
            verification_status="address_verified",
        )
        dataset.add_location(loc)

    assert dataset.current_count == 10
    assert dataset.remaining_capacity == 0

    # Attempting to add an 11th location must be rejected
    overflow_loc = ReferenceLocation(
        id="ref-011",
        name="Overflow Institution",
        published_address="Sector 11, Knowledge Park",
        city_area="Punjab",
        source_url="https://example.edu",
        verification_timestamp="2026-10-25T00:00:00+00:00",
        verification_status="address_verified",
    )
    with pytest.raises(ValueError, match="target capacity of 10 reached"):
        dataset.add_location(overflow_loc)


def test_dataset_rejects_duplicate_ids_or_names():
    """Dataset prevents duplicate IDs and duplicate names."""
    dataset = load_reference_dataset()

    duplicate_id_loc = ReferenceLocation(
        id="ref-001",  # Existing ID
        name="Another Camp",
        published_address="Paloura",
        city_area="Jammu",
        source_url="https://bsf.gov.in",
        verification_timestamp="2026-10-25T00:00:00+00:00",
        verification_status="address_verified",
    )
    with pytest.raises(ValueError, match="already exists in dataset"):
        dataset.add_location(duplicate_id_loc)

    duplicate_name_loc = ReferenceLocation(
        id="ref-007",
        name="Chandigarh University",  # Existing Name
        published_address="Different campus",
        city_area="Mohali",
        source_url="https://cuchd.in",
        verification_timestamp="2026-10-25T00:00:00+00:00",
        verification_status="address_verified",
    )
    with pytest.raises(ValueError, match="already exists in dataset"):
        dataset.add_location(duplicate_name_loc)


def test_resolve_reference_coordinates_geocoded():
    """Geocoded reference locations resolve to coordinates and display labels."""
    dataset = load_reference_dataset()

    lat, lon, label = resolve_reference_coordinates("Chandigarh University", dataset)
    assert abs(lat - 30.7686) < 0.01
    assert abs(lon - 76.5750) < 0.01
    assert "Chandigarh University" in label

    # Look up by ID
    lat_id, lon_id, label_id = resolve_reference_coordinates("ref-006", dataset)
    assert abs(lat_id - 28.5042) < 0.01
    assert abs(lon_id - 77.0490) < 0.01
    assert "Northcap University" in label_id or "The NorthCap University" in label_id


def test_resolve_reference_coordinates_unresolved_raises_geocoding_error():
    """Unresolved reference locations raise GeocodingError honestly rather than guessing."""
    dataset = load_reference_dataset()

    with pytest.raises(GeocodingError, match="does not have verified/geocoded coordinates"):
        resolve_reference_coordinates("FTR HQ BSF Jammu, Paloura Camp", dataset)

    with pytest.raises(GeocodingError, match="not found in reference dataset"):
        resolve_reference_coordinates("Non-Existent University", dataset)


def test_map_centering_with_reference_location():
    """Geocoded reference coordinates center the interactive Folium map cleanly."""
    dataset = load_reference_dataset()
    lat, lon, label = resolve_reference_coordinates("Chandigarh University", dataset)

    # Center a 15 km exploration map on Chandigarh University
    fmap = build_nature_map(
        center_lat=lat,
        center_lon=lon,
        radius_km=15.0,
        places=[],
        center_label=label,
    )

    map_html = fmap.get_root().render()
    # Folium map must render with the center coordinates
    assert f"{lat}" in map_html or f"{lat:.4f}" in map_html
    assert "Search Radius: 15.0 km" in map_html


def test_radius_and_distance_calculations_with_reference_points():
    """Calculate geodesic distances and radius inclusions between reference points and features."""
    dataset = load_reference_dataset()
    cu = dataset.get_by_name("Chandigarh University")
    ncu = dataset.get_by_name("The NorthCap University")

    assert cu is not None and cu.coordinates is not None
    assert ncu is not None and ncu.coordinates is not None

    # Straight-line distance between Chandigarh University (Mohali) and The NorthCap University (Gurugram)
    dist_cu_ncu = calculate_reference_distance(cu, ncu)
    # Expected distance is ~256 km
    assert 240.0 < dist_cu_ncu < 270.0

    # Distance from Chandigarh University to Sukhna Lake, Chandigarh (30.7421, 76.8188)
    sukhna_lat, sukhna_lon = 30.7421, 76.8188
    dist_to_sukhna = calculate_haversine_distance(
        cu.coordinates[0], cu.coordinates[1],
        sukhna_lat, sukhna_lon,
    )
    # Expected distance is ~23 km
    assert 20.0 < dist_to_sukhna < 26.0

    # Test radius filtering from Chandigarh University:
    # 30 km radius should include Sukhna Lake
    assert (
        is_within_radius(
            cu.coordinates[0], cu.coordinates[1],
            sukhna_lat, sukhna_lon,
            radius_km=30.0,
        )
        is True
    )
    # 10 km radius should exclude Sukhna Lake
    assert (
        is_within_radius(
            cu.coordinates[0], cu.coordinates[1],
            sukhna_lat, sukhna_lon,
            radius_km=10.0,
        )
        is False
    )

    # Test find_references_within_radius around Chandigarh (30.7333, 76.7794)
    # Within 30 km, Chandigarh University (~20km away) should match, NCU (~250km away) should not
    nearby_refs = find_references_within_radius(30.7333, 76.7794, radius_km=30.0, dataset=dataset)
    assert len(nearby_refs) == 1
    found_loc, found_dist = nearby_refs[0]
    assert found_loc.name == "Chandigarh University"
    assert 15.0 < found_dist < 25.0


def test_save_and_reload_dataset_roundtrip(tmp_path: Path):
    """Test saving and re-loading reference dataset preserves all fields and types."""
    dataset = load_reference_dataset()
    temp_file = tmp_path / "reference_locations_test.json"

    save_reference_dataset(dataset, temp_file)
    reloaded = load_reference_dataset(temp_file)

    assert reloaded.current_count == dataset.current_count
    assert reloaded.target_capacity == dataset.target_capacity
    assert reloaded.remaining_capacity == dataset.remaining_capacity

    for orig, reload_loc in zip(dataset.locations, reloaded.locations):
        assert orig.id == reload_loc.id
        assert orig.name == reload_loc.name
        assert orig.published_address == reload_loc.published_address
        assert orig.city_area == reload_loc.city_area
        assert orig.source_url == reload_loc.source_url
        assert orig.coordinates == reload_loc.coordinates
        assert orig.coordinate_status == reload_loc.coordinate_status
        assert orig.coordinate_source == reload_loc.coordinate_source
        assert orig.is_natural_feature == reload_loc.is_natural_feature
