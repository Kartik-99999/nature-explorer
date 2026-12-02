"""Service utilities for loading and interacting with the reference-location dataset.

This module provides data loading, persistence, and geospatial helper functions
for reference locations used to test address resolution, geocoding consistency,
map centering, and radius calculations.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List, Optional, Tuple

from models.reference_location import (
    MAX_DATASET_CAPACITY,
    ReferenceDataset,
    ReferenceLocation,
)
from services.distance import calculate_haversine_distance, is_within_radius
from services.geocoding import GeocodingError

logger = logging.getLogger(__name__)

# Default file location in project structure
DEFAULT_REFERENCE_DATASET_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "reference_locations.json"
)


def load_reference_dataset(path: Optional[Path | str] = None) -> ReferenceDataset:
    """Load and validate the reference-location dataset from JSON file.

    Args:
        path: Optional explicit file path. Defaults to data/reference_locations.json.

    Returns:
        Validated ReferenceDataset instance.

    Raises:
        FileNotFoundError: If the dataset file does not exist.
        ValueError: If JSON syntax or dataset constraints are violated.
    """
    target_path = Path(path) if path else DEFAULT_REFERENCE_DATASET_PATH

    if not target_path.exists():
        raise FileNotFoundError(f"Reference dataset file not found at: {target_path}")

    with open(target_path, "r", encoding="utf-8") as f:
        try:
            raw_data = json.load(f)
        except json.JSONDecodeError as err:
            raise ValueError(f"Malformed JSON in reference dataset '{target_path}': {err}") from err

    dataset = ReferenceDataset.from_dict(raw_data)
    dataset.validate()
    return dataset


def save_reference_dataset(dataset: ReferenceDataset, path: Optional[Path | str] = None) -> None:
    """Serialize and save ReferenceDataset to disk.

    Args:
        dataset: Validated ReferenceDataset instance.
        path: Optional explicit file path. Defaults to data/reference_locations.json.
    """
    dataset.validate()
    target_path = Path(path) if path else DEFAULT_REFERENCE_DATASET_PATH
    target_path.parent.mkdir(parents=True, exist_ok=True)

    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(dataset.to_dict(), f, indent=2, ensure_ascii=False)
        f.write("\n")


def get_reference_location(
    name_or_id: str, dataset: Optional[ReferenceDataset] = None
) -> Optional[ReferenceLocation]:
    """Look up a reference location by ID or name.

    Args:
        name_or_id: Reference ID (e.g. 'ref-005') or name ('Chandigarh University').
        dataset: Optional pre-loaded ReferenceDataset.

    Returns:
        Matching ReferenceLocation or None.
    """
    ds = dataset or load_reference_dataset()
    loc = ds.get_by_id(name_or_id)
    if loc is not None:
        return loc
    return ds.get_by_name(name_or_id)


def resolve_reference_coordinates(
    name_or_id: str, dataset: Optional[ReferenceDataset] = None
) -> Tuple[float, float, str]:
    """Resolve a reference location's verified coordinates for map centering or search testing.

    Args:
        name_or_id: Reference ID or institution name.
        dataset: Optional pre-loaded dataset.

    Returns:
        (latitude, longitude, display_label) tuple.

    Raises:
        GeocodingError: If the reference location does not exist or has unresolved coordinates.
    """
    loc = get_reference_location(name_or_id, dataset)
    if loc is None:
        raise GeocodingError(f"Reference location '{name_or_id}' not found in reference dataset.")

    if loc.coordinates is None:
        raise GeocodingError(
            f"Reference location '{loc.name}' does not have verified/geocoded coordinates "
            f"(status: {loc.coordinate_status}). Coordinates cannot be fabricated."
        )

    lat, lon = loc.coordinates
    label = loc.geocoded_label or f"{loc.name} ({loc.city_area})"
    return lat, lon, label


def calculate_reference_distance(
    loc_a: ReferenceLocation, loc_b: ReferenceLocation
) -> float:
    """Calculate straight-line Haversine distance in km between two geocoded reference points.

    Raises:
        ValueError: If either reference location lacks coordinates.
    """
    if loc_a.coordinates is None:
        raise ValueError(f"Reference location '{loc_a.name}' lacks verified coordinates.")
    if loc_b.coordinates is None:
        raise ValueError(f"Reference location '{loc_b.name}' lacks verified coordinates.")

    return calculate_haversine_distance(
        loc_a.coordinates[0], loc_a.coordinates[1],
        loc_b.coordinates[0], loc_b.coordinates[1],
    )


def find_references_within_radius(
    center_lat: float,
    center_lon: float,
    radius_km: float,
    dataset: Optional[ReferenceDataset] = None,
) -> List[Tuple[ReferenceLocation, float]]:
    """Find all geocoded reference points within a specified radius of query coordinates.

    Returns:
        List of (ReferenceLocation, distance_km) sorted by distance.
    """
    ds = dataset or load_reference_dataset()
    matches: List[Tuple[ReferenceLocation, float]] = []

    for loc in ds.geocoded_locations:
        assert loc.coordinates is not None
        lat, lon = loc.coordinates
        if is_within_radius(center_lat, center_lon, lat, lon, radius_km):
            dist = calculate_haversine_distance(center_lat, center_lon, lat, lon)
            matches.append((loc, dist))

    matches.sort(key=lambda item: item[1])
    return matches
