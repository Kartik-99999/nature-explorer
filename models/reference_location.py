"""Data models for test reference locations and datasets.

These reference points are known institutions used strictly for testing address
resolution, geocoding consistency, map centering, and radius calculations.
They are NOT natural features and must NEVER be treated as ground-truth natural
features or evidence of public access.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from models.coordinates import validate_coordinates

MAX_DATASET_CAPACITY: int = 10


@dataclass
class ReferenceLocation:
    """Represents a single known institution/location used as a test reference point.

    Attributes:
        id: Stable unique identifier (e.g. 'ref-001').
        name: Official name of the institution or location.
        published_address: Official address as published by the institution.
        city_area: General city, town, or administrative area.
        source_url: Source link (institutional website, official directory).
        verification_timestamp: ISO 8601 timestamp when published details were verified.
        verification_status: Status flag (e.g. 'address_verified', 'geocoded_verified').
        category: Broad category classification (defaults to 'institution').
        is_natural_feature: Strictly False for institutional reference points.
        postal_code: PIN/Postal code if available.
        coordinates: Optional (latitude, longitude) tuple. None if unverified/unresolved.
        coordinate_source: Source of coordinates (e.g. 'nominatim_osm', 'independent_survey').
        coordinate_status: 'unresolved', 'geocoded', or 'independently_verified'.
        geocoded_label: Nominatim or provider display name if geocoded.
        notes: Contextual documentation and verification details.
    """

    id: str
    name: str
    published_address: str
    city_area: str
    source_url: str
    verification_timestamp: str
    verification_status: str
    category: str = "institution"
    is_natural_feature: bool = False
    postal_code: Optional[str] = None
    coordinates: Optional[Tuple[float, float]] = None
    coordinate_source: Optional[str] = None
    coordinate_status: str = "unresolved"
    geocoded_label: Optional[str] = None
    notes: str = ""

    def __post_init__(self) -> None:
        """Validate fields upon initialization."""
        self.validate()

    def validate(self) -> None:
        """Ensure all fields conform to data honesty and geospatial constraints."""
        if not self.id or not self.id.strip():
            raise ValueError("ReferenceLocation id cannot be empty.")
        if not self.name or not self.name.strip():
            raise ValueError("ReferenceLocation name cannot be empty.")
        if not self.published_address or not self.published_address.strip():
            raise ValueError("ReferenceLocation published_address cannot be empty.")
        if not self.city_area or not self.city_area.strip():
            raise ValueError("ReferenceLocation city_area cannot be empty.")
        if not self.source_url or not (
            self.source_url.startswith("http://") or self.source_url.startswith("https://")
        ):
            raise ValueError(f"ReferenceLocation source_url must be a valid HTTP(S) URL: {self.source_url}")

        # Natural feature constraint: institutional references are NOT natural features
        if self.is_natural_feature:
            raise ValueError("ReferenceLocation cannot be classified as a natural feature.")

        # Timestamp validation
        try:
            datetime.fromisoformat(self.verification_timestamp)
        except (ValueError, TypeError) as err:
            raise ValueError(f"Invalid ISO 8601 verification_timestamp '{self.verification_timestamp}': {err}") from err

        # Coordinate honesty validation
        if self.coordinates is not None:
            if not isinstance(self.coordinates, (tuple, list)) or len(self.coordinates) != 2:
                raise ValueError("coordinates must be a 2-tuple of (latitude, longitude) or None.")
            lat, lon = self.coordinates
            validate_coordinates(lat, lon)
            if self.coordinate_status not in ("geocoded", "independently_verified"):
                raise ValueError(
                    f"coordinate_status must be 'geocoded' or 'independently_verified' when coordinates are provided, got '{self.coordinate_status}'."
                )
            if not self.coordinate_source:
                raise ValueError("coordinate_source must be specified when coordinates are present.")
        else:
            if self.coordinate_status not in ("unresolved", "pending"):
                raise ValueError(
                    f"coordinate_status must be 'unresolved' or 'pending' when coordinates are None, got '{self.coordinate_status}'."
                )
            if self.coordinate_source is not None:
                raise ValueError("coordinate_source must be None when coordinates are not provided.")

    def to_dict(self) -> Dict[str, Any]:
        """Serialize location to dictionary."""
        data: Dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "is_natural_feature": self.is_natural_feature,
            "published_address": self.published_address,
            "city_area": self.city_area,
            "postal_code": self.postal_code,
            "source_url": self.source_url,
            "verification_timestamp": self.verification_timestamp,
            "verification_status": self.verification_status,
            "coordinates": (
                {"latitude": self.coordinates[0], "longitude": self.coordinates[1]}
                if self.coordinates is not None
                else None
            ),
            "coordinate_source": self.coordinate_source,
            "coordinate_status": self.coordinate_status,
            "notes": self.notes,
        }
        if self.geocoded_label:
            data["geocoded_label"] = self.geocoded_label
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ReferenceLocation:
        """Instantiate ReferenceLocation from dictionary."""
        coords_raw = data.get("coordinates")
        coords: Optional[Tuple[float, float]] = None
        if coords_raw:
            if isinstance(coords_raw, dict):
                coords = (float(coords_raw["latitude"]), float(coords_raw["longitude"]))
            elif isinstance(coords_raw, (list, tuple)) and len(coords_raw) == 2:
                coords = (float(coords_raw[0]), float(coords_raw[1]))

        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            published_address=str(data["published_address"]),
            city_area=str(data["city_area"]),
            source_url=str(data["source_url"]),
            verification_timestamp=str(data["verification_timestamp"]),
            verification_status=str(data["verification_status"]),
            category=str(data.get("category", "institution")),
            is_natural_feature=bool(data.get("is_natural_feature", False)),
            postal_code=data.get("postal_code"),
            coordinates=coords,
            coordinate_source=data.get("coordinate_source"),
            coordinate_status=str(data.get("coordinate_status", "unresolved")),
            geocoded_label=data.get("geocoded_label"),
            notes=str(data.get("notes", "")),
        )


@dataclass
class ReferenceDataset:
    """Manages the reference location dataset envelope and capacity constraints.

    Enforces target capacity (10 locations) to allow exactly 4 additional entries
    to be incorporated cleanly without inventing placeholder records.
    """

    schema_version: str = "1.0.0"
    dataset_purpose: str = "test_reference_points"
    disclaimer: str = (
        "These reference locations are test anchor points for validating address "
        "resolution, geocoding consistency, map centering, and radius calculations. "
        "They are institutions, NOT natural features, and must never be treated as "
        "ground-truth natural features or evidence of public access."
    )
    target_capacity: int = MAX_DATASET_CAPACITY
    locations: List[ReferenceLocation] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.validate()

    @property
    def current_count(self) -> int:
        """Return the number of populated reference locations."""
        return len(self.locations)

    @property
    def remaining_capacity(self) -> int:
        """Return the remaining slots available before reaching target capacity."""
        return max(0, self.target_capacity - self.current_count)

    def validate(self) -> None:
        """Validate dataset envelope, constraints, and child records."""
        if self.current_count > self.target_capacity:
            raise ValueError(
                f"Dataset exceeds target capacity: {self.current_count} > {self.target_capacity}."
            )

        seen_ids = set()
        seen_names = set()
        for loc in self.locations:
            loc.validate()
            if loc.id in seen_ids:
                raise ValueError(f"Duplicate reference location ID: '{loc.id}'.")
            if loc.name in seen_names:
                raise ValueError(f"Duplicate reference location name: '{loc.name}'.")
            seen_ids.add(loc.id)
            seen_names.add(loc.name)

    def add_location(self, location: ReferenceLocation) -> None:
        """Add a location to the dataset, enforcing target capacity bounds."""
        if self.current_count >= self.target_capacity:
            raise ValueError(
                f"Cannot add location '{location.name}': target capacity of {self.target_capacity} reached."
            )
        location.validate()
        if any(loc.id == location.id for loc in self.locations):
            raise ValueError(f"Location ID '{location.id}' already exists in dataset.")
        if any(loc.name == location.name for loc in self.locations):
            raise ValueError(f"Location name '{location.name}' already exists in dataset.")

        self.locations.append(location)

    def get_by_id(self, ref_id: str) -> Optional[ReferenceLocation]:
        """Look up reference location by ID."""
        for loc in self.locations:
            if loc.id == ref_id:
                return loc
        return None

    def get_by_name(self, name: str) -> Optional[ReferenceLocation]:
        """Look up reference location by exact name (case-insensitive)."""
        target = name.strip().lower()
        for loc in self.locations:
            if loc.name.strip().lower() == target:
                return loc
        return None

    @property
    def geocoded_locations(self) -> List[ReferenceLocation]:
        """Filter locations with valid geocoded coordinates."""
        return [loc for loc in self.locations if loc.coordinates is not None]

    @property
    def unresolved_locations(self) -> List[ReferenceLocation]:
        """Filter locations without verified coordinates."""
        return [loc for loc in self.locations if loc.coordinates is None]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize dataset envelope to dictionary matching JSON specification."""
        return {
            "schema_version": self.schema_version,
            "dataset_purpose": self.dataset_purpose,
            "disclaimer": self.disclaimer,
            "capacity": {
                "target_capacity": self.target_capacity,
                "current_count": self.current_count,
                "remaining_capacity": self.remaining_capacity,
            },
            "locations": [loc.to_dict() for loc in self.locations],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ReferenceDataset:
        """Construct ReferenceDataset from parsed JSON dictionary."""
        cap_info = data.get("capacity", {})
        target_capacity = cap_info.get("target_capacity", MAX_DATASET_CAPACITY)
        locations_raw = data.get("locations", [])
        locations = [ReferenceLocation.from_dict(loc_data) for loc_data in locations_raw]

        return cls(
            schema_version=data.get("schema_version", "1.0.0"),
            dataset_purpose=data.get("dataset_purpose", "test_reference_points"),
            disclaimer=data.get(
                "disclaimer",
                "These reference locations are test anchor points...",
            ),
            target_capacity=target_capacity,
            locations=locations,
        )
