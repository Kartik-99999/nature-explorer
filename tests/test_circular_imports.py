"""Regression tests verifying the absence of circular imports across models and services.

Ensures that importing modules in any sequence from a clean Python interpreter
does not trigger partially initialized module errors (e.g. MAX_DATASET_CAPACITY
from models.reference_location or validate_coordinates from services.distance).
"""

from __future__ import annotations

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "import_snippet",
    [
        "import app",
        "import models",
        "import services",
        "import services.reference_data",
        "import models.reference_location",
        "from models.place import Place, SearchResult",
        "from models.reference_location import MAX_DATASET_CAPACITY, ReferenceDataset, ReferenceLocation",
        "from services.distance import validate_coordinates, calculate_haversine_distance",
        "from services.reference_data import load_reference_dataset",
        "from models.place import Place; from services.reference_data import load_reference_dataset",
        "from services.reference_data import load_reference_dataset; from models.place import Place",
        "import models; import services",
        "import services; import models",
        "from models import validate_coordinates; from services import validate_coordinates",
        "import services.regional_ingestion",
        "import services.offline_search",
        "import services.hybrid_search",
        "import services.terrain_elevation",
        "import web",
        "import web.serializers",
        "import web.api",
    ],
)
def test_imports_in_fresh_python_process(import_snippet: str):
    """Verify that importing modules in fresh processes succeeds without circular import errors."""
    result = subprocess.run(
        [sys.executable, "-c", import_snippet],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"Import failed for snippet: {import_snippet}\n"
        f"STDOUT:\n{result.stdout}\n"
        f"STDERR:\n{result.stderr}"
    )


def test_validate_coordinates_consistency_across_modules():
    """Verify validate_coordinates behavior is identical via models.coordinates and services.distance."""
    from models.coordinates import validate_coordinates as validate_model
    from services.distance import validate_coordinates as validate_service

    # Both must accept valid coordinates
    validate_model(30.7333, 76.7794)
    validate_service(30.7333, 76.7794)

    # Both must raise on out-of-bounds coordinates
    with pytest.raises(ValueError, match="Latitude 95.0 is outside valid range"):
        validate_model(95.0, 76.7794)
    with pytest.raises(ValueError, match="Latitude 95.0 is outside valid range"):
        validate_service(95.0, 76.7794)

    # Both must raise on non-numeric types
    with pytest.raises(TypeError, match="Coordinates must be numeric"):
        validate_model("invalid", 76.7794)  # type: ignore
    with pytest.raises(TypeError, match="Coordinates must be numeric"):
        validate_service("invalid", 76.7794)  # type: ignore
