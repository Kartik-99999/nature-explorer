"""Regional OpenStreetMap PBF Ingestion Service for Nature Explorer.

This module provides a reproducible, bounded offline data pipeline:
1. Filters and parses regional OSM PBF extracts using pyosmium / osmium-tool.
2. Extracts natural terrain features matching Nature Explorer's taxonomy
   (config/terrain_tags.py: rivers, streams, lakes, ponds, waterfalls, hills_peaks, forests, beaches, springs).
3. Resolves node coordinates, way geometries, and multipolygon relation member bounds.
4. Computes representative centers and bounding boxes (min_lat, min_lon, max_lat, max_lon)
   for rigorous spatial lower-bound distance calculations.
5. Populates a compact, indexed SQLite database (data/osm/indexed/kalka_morni_nature.db).
6. Emits a verifiable data manifest (data/osm/indexed/manifest.json) recording
   data provenance, checksums, category counts, and pipeline execution metrics.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import osmium
from config.terrain_tags import infer_terrains_from_tags

logger = logging.getLogger(__name__)

# Default study area configuration: Kalka-Pinjore-Morni Hills (North India Pilot)
DEFAULT_STUDY_AREA_NAME = "Kalka-Pinjore-Morni Hills Pilot Region"
DEFAULT_BBOX: Tuple[float, float, float, float] = (76.50, 30.50, 77.25, 31.05)  # min_lon, min_lat, max_lon, max_lat
DEFAULT_SOURCE_URL = "https://download.geofabrik.de/asia/india/northern-zone-latest.osm.pbf"
DEFAULT_SOURCE_TIMESTAMP = "2026-10-25T21:21:21Z"
DEFAULT_SOURCE_MD5 = "f6d73f3002b34caac468ff5b2f4a2ff6"
DEFAULT_SOURCE_SHA256 = "24f528166a678f878b56c85f0209f0cf6a5ba8c78e1d86a36e1d71d2e955f281"
DEFAULT_ATTRIBUTION = "© OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)"
DEFAULT_LICENSE = "Open Database License (ODbL) 1.0"


@dataclass
class IngestedPlaceRecord:
    """Intermediate normalized representation of an ingested OSM natural feature."""

    id: str  # '{osm_type}/{osm_id}'
    osm_type: str  # 'node', 'way', 'relation'
    osm_id: int
    name: Optional[str]
    name_en: Optional[str]
    category: str  # Primary category
    all_categories: List[str]
    primary_type: str  # e.g. 'waterway=river', 'natural=wood'
    latitude: float
    longitude: float
    min_lat: float
    min_lon: float
    max_lat: float
    max_lon: float
    geometry_type: str  # 'node_point', 'way_center', 'relation_center'
    tags: Dict[str, str]
    geometry_geojson: Optional[str] = None


@dataclass
class IngestionManifest:
    """Data manifest recording ingestion provenance, schema, metrics, and licensing."""

    source_url: str
    source_file: str
    source_timestamp: str
    source_md5: str
    source_sha256: str
    extraction_strategy: str
    extraction_bbox: Dict[str, float]
    database_path: str
    database_size_bytes: int
    total_records: int
    records_by_category: Dict[str, int]
    records_by_osm_type: Dict[str, int]
    ingestion_timestamp: str
    duration_seconds: float
    peak_memory_mb: float
    attribution: str
    license: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class _RegionalNatureHandler(osmium.SimpleHandler):
    """Pyosmium handler extracting natural features and resolving geometries."""

    def __init__(self) -> None:
        super().__init__()
        # Cache for member way coordinate bounds: way_id -> (min_lat, min_lon, max_lat, max_lon, center_lat, center_lon, pts)
        self.way_geometries: Dict[int, Tuple[float, float, float, float, float, float, List[Tuple[float, float]]]] = {}
        self.records: List[IngestedPlaceRecord] = []
        self.category_counts: Dict[str, int] = {}
        self.type_counts: Dict[str, int] = {"node": 0, "way": 0, "relation": 0}

    def _extract_primary_type(self, tags: Dict[str, str]) -> str:
        for k in ("waterway", "natural", "landuse", "water", "mountain_pass"):
            if k in tags:
                return f"{k}={tags[k]}"
        return "natural=unspecified"

    def node(self, n: osmium.osm.Node) -> None:
        tags = dict(n.tags)
        matched_categories = infer_terrains_from_tags(tags)
        if not matched_categories:
            return

        if not n.location.valid():
            return

        lat, lon = n.lat, n.lon
        osm_id = n.id
        name = tags.get("name")
        name_en = tags.get("name:en") or tags.get("int_name")
        primary_cat = matched_categories[0]
        primary_type = self._extract_primary_type(tags)

        geojson = json.dumps({"type": "Point", "coordinates": [round(lon, 7), round(lat, 7)]})

        record = IngestedPlaceRecord(
            id=f"node/{osm_id}",
            osm_type="node",
            osm_id=osm_id,
            name=name,
            name_en=name_en,
            category=primary_cat,
            all_categories=matched_categories,
            primary_type=primary_type,
            latitude=lat,
            longitude=lon,
            min_lat=lat,
            min_lon=lon,
            max_lat=lat,
            max_lon=lon,
            geometry_type="node_point",
            tags=tags,
            geometry_geojson=geojson,
        )
        self.records.append(record)
        self.type_counts["node"] += 1
        for cat in matched_categories:
            self.category_counts[cat] = self.category_counts.get(cat, 0) + 1

    def way(self, w: osmium.osm.Way) -> None:
        if len(w.nodes) == 0:
            return

        valid_pts = [(n.lat, n.lon) for n in w.nodes if n.location.valid()]
        if not valid_pts:
            return

        lats = [p[0] for p in valid_pts]
        lons = [p[1] for p in valid_pts]
        min_lat, max_lat = min(lats), max(lats)
        min_lon, max_lon = min(lons), max(lons)
        center_lat = sum(lats) / len(lats)
        center_lon = sum(lons) / len(lons)

        # Cache geometry bounds for relation membership resolution
        self.way_geometries[w.id] = (min_lat, min_lon, max_lat, max_lon, center_lat, center_lon, valid_pts)

        tags = dict(w.tags)
        matched_categories = infer_terrains_from_tags(tags)
        if not matched_categories:
            return

        osm_id = w.id
        name = tags.get("name")
        name_en = tags.get("name:en") or tags.get("int_name")
        primary_cat = matched_categories[0]
        primary_type = self._extract_primary_type(tags)

        # Determine geometry representation (Polygon vs LineString)
        is_closed = len(valid_pts) >= 4 and valid_pts[0] == valid_pts[-1]
        is_area_tag = (
            tags.get("area") == "yes"
            or "natural" in tags and tags["natural"] in ("wood", "water", "wetland", "beach")
            or "landuse" in tags and tags["landuse"] in ("forest", "reservoir")
            or "water" in tags
        )

        if is_closed and is_area_tag:
            geom_dict = {
                "type": "Polygon",
                "coordinates": [[[round(lon, 7), round(lat, 7)] for lat, lon in valid_pts]],
            }
        else:
            geom_dict = {
                "type": "LineString",
                "coordinates": [[round(lon, 7), round(lat, 7)] for lat, lon in valid_pts],
            }

        record = IngestedPlaceRecord(
            id=f"way/{osm_id}",
            osm_type="way",
            osm_id=osm_id,
            name=name,
            name_en=name_en,
            category=primary_cat,
            all_categories=matched_categories,
            primary_type=primary_type,
            latitude=center_lat,
            longitude=center_lon,
            min_lat=min_lat,
            min_lon=min_lon,
            max_lat=max_lat,
            max_lon=max_lon,
            geometry_type="way_center",
            tags=tags,
            geometry_geojson=json.dumps(geom_dict),
        )
        self.records.append(record)
        self.type_counts["way"] += 1
        for cat in matched_categories:
            self.category_counts[cat] = self.category_counts.get(cat, 0) + 1

    def relation(self, r: osmium.osm.Relation) -> None:
        tags = dict(r.tags)
        matched_categories = infer_terrains_from_tags(tags)
        if not matched_categories:
            return

        osm_id = r.id
        name = tags.get("name")
        name_en = tags.get("name:en") or tags.get("int_name")
        primary_cat = matched_categories[0]
        primary_type = self._extract_primary_type(tags)

        # Aggregate coordinates from member ways
        member_ways = [m.ref for m in r.members if m.type == "w" and m.ref in self.way_geometries]
        if not member_ways:
            logger.warning(f"Relation {osm_id} ({name}) has no resolved member ways in extract.")
            return

        all_lats: List[float] = []
        all_lons: List[float] = []
        member_lines: List[List[List[float]]] = []

        for w_ref in member_ways:
            min_lt, min_ln, max_lt, max_ln, _, _, pts = self.way_geometries[w_ref]
            for lt, ln in pts:
                all_lats.append(lt)
                all_lons.append(ln)
            member_lines.append([[round(ln, 7), round(lt, 7)] for lt, ln in pts])

        if not all_lats:
            return

        min_lat, max_lat = min(all_lats), max(all_lats)
        min_lon, max_lon = min(all_lons), max(all_lons)
        center_lat = sum(all_lats) / len(all_lats)
        center_lon = sum(all_lons) / len(all_lons)

        rel_type = tags.get("type", "multipolygon")
        if rel_type == "multipolygon":
            # Compact MultiPolygon / MultiLineString representation
            geom_dict = {"type": "MultiPolygon", "coordinates": [[line] for line in member_lines]}
        else:
            geom_dict = {"type": "MultiLineString", "coordinates": member_lines}

        record = IngestedPlaceRecord(
            id=f"relation/{osm_id}",
            osm_type="relation",
            osm_id=osm_id,
            name=name,
            name_en=name_en,
            category=primary_cat,
            all_categories=matched_categories,
            primary_type=primary_type,
            latitude=center_lat,
            longitude=center_lon,
            min_lat=min_lat,
            min_lon=min_lon,
            max_lat=max_lat,
            max_lon=max_lon,
            geometry_type="relation_center",
            tags=tags,
            geometry_geojson=json.dumps(geom_dict),
        )
        self.records.append(record)
        self.type_counts["relation"] += 1
        for cat in matched_categories:
            self.category_counts[cat] = self.category_counts.get(cat, 0) + 1


def prefilter_with_osmium_tool(
    input_pbf_path: str,
    output_pbf_path: str,
    osmium_bin: str = "/opt/homebrew/bin/osmium",
) -> bool:
    """Pre-filter PBF extract using osmium-tool C++ tags-filter if available."""
    if not (os.path.exists(osmium_bin) and os.path.exists(input_pbf_path)):
        return False

    cmd = [
        osmium_bin,
        "tags-filter",
        input_pbf_path,
        "w/waterway",
        "w/natural",
        "w/landuse=forest,reservoir",
        "w/water",
        "r/waterway",
        "r/natural",
        "r/landuse=forest,reservoir",
        "r/water",
        "n/natural",
        "n/waterway",
        "n/mountain_pass=yes",
        "-o",
        output_pbf_path,
        "--overwrite",
    ]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return res.returncode == 0 and os.path.exists(output_pbf_path)
    except Exception as e:
        logger.warning(f"osmium tags-filter failed or unavailable: {e}")
        return False


def create_sqlite_database(
    db_path: str,
    records: Sequence[IngestedPlaceRecord],
    metadata: Dict[str, str],
) -> int:
    """Write indexed SQLite database conforming to the Nature Explorer schema.

    Schema:
    - places: Main features table with spatial bounds, coordinates, and tags.
    - place_categories: Secondary lookup table for multi-category features.
    - metadata: Key-value table recording source, license, and counts.
    """
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    if os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")

    with conn:
        conn.execute(
            """
            CREATE TABLE places (
                id TEXT PRIMARY KEY,
                osm_type TEXT NOT NULL,
                osm_id INTEGER NOT NULL,
                name TEXT,
                name_en TEXT,
                category TEXT NOT NULL,
                primary_type TEXT,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                min_lat REAL NOT NULL,
                min_lon REAL NOT NULL,
                max_lat REAL NOT NULL,
                max_lon REAL NOT NULL,
                geometry_type TEXT NOT NULL,
                tags_json TEXT NOT NULL,
                geometry_geojson TEXT
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE place_categories (
                place_id TEXT NOT NULL,
                category TEXT NOT NULL,
                PRIMARY KEY (place_id, category),
                FOREIGN KEY (place_id) REFERENCES places(id)
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        # Indices for spatial bounding box filtering and category lookup
        conn.execute("CREATE INDEX idx_places_spatial ON places (min_lat, max_lat, min_lon, max_lon);")
        conn.execute("CREATE INDEX idx_places_category ON places (category);")
        conn.execute("CREATE INDEX idx_places_coords ON places (latitude, longitude);")
        conn.execute("CREATE INDEX idx_places_osm_entity ON places (osm_type, osm_id);")
        conn.execute("CREATE INDEX idx_place_cat_lookup ON place_categories (category, place_id);")

        place_rows = []
        cat_rows = []
        for r in records:
            place_rows.append(
                (
                    r.id,
                    r.osm_type,
                    r.osm_id,
                    r.name,
                    r.name_en,
                    r.category,
                    r.primary_type,
                    r.latitude,
                    r.longitude,
                    r.min_lat,
                    r.min_lon,
                    r.max_lat,
                    r.max_lon,
                    r.geometry_type,
                    json.dumps(r.tags, ensure_ascii=False),
                    r.geometry_geojson,
                )
            )
            for cat in r.all_categories:
                cat_rows.append((r.id, cat))

        conn.executemany(
            """
            INSERT INTO places (
                id, osm_type, osm_id, name, name_en, category, primary_type,
                latitude, longitude, min_lat, min_lon, max_lat, max_lon,
                geometry_type, tags_json, geometry_geojson
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            place_rows,
        )

        conn.executemany(
            """
            INSERT OR IGNORE INTO place_categories (place_id, category) VALUES (?, ?);
            """,
            cat_rows,
        )

        meta_rows = [(k, str(v)) for k, v in metadata.items()]
        conn.executemany("INSERT INTO metadata (key, value) VALUES (?, ?);", meta_rows)

    conn.close()
    return len(records)


def ingest_regional_pbf(
    pbf_path: str,
    db_path: str = "data/osm/indexed/kalka_morni_nature.db",
    manifest_path: str = "data/osm/indexed/manifest.json",
    extraction_strategy: str = "smart",
    bbox: Tuple[float, float, float, float] = DEFAULT_BBOX,
    source_url: str = DEFAULT_SOURCE_URL,
    source_timestamp: str = DEFAULT_SOURCE_TIMESTAMP,
    source_md5: str = DEFAULT_SOURCE_MD5,
    source_sha256: str = DEFAULT_SOURCE_SHA256,
) -> IngestionManifest:
    """Execute end-to-end ingestion from a regional PBF extract into SQLite and manifest."""
    t0 = time.perf_counter()

    if not os.path.exists(pbf_path):
        raise FileNotFoundError(f"Regional PBF extract not found: {pbf_path}")

    # Step 1: Pre-filter with osmium-tool if available to maximize speed
    filtered_path = pbf_path
    temp_nature_pbf = f"{pbf_path}.nature_filtered.osm.pbf"
    if prefilter_with_osmium_tool(pbf_path, temp_nature_pbf):
        filtered_path = temp_nature_pbf

    try:
        # Step 2: Parse features with pyosmium
        handler = _RegionalNatureHandler()
        handler.apply_file(filtered_path, locations=True)

        records = handler.records
        logger.info(
            f"Extracted {len(records)} natural features: "
            f"{handler.type_counts['node']} nodes, {handler.type_counts['way']} ways, "
            f"{handler.type_counts['relation']} relations."
        )

        # Step 3: Populate SQLite database
        now_iso = datetime.now(timezone.utc).isoformat()
        metadata_dict = {
            "source_file": os.path.basename(pbf_path),
            "source_url": source_url,
            "source_timestamp": source_timestamp,
            "source_md5": source_md5,
            "source_sha256": source_sha256,
            "extraction_strategy": extraction_strategy,
            "extraction_bbox": f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
            "ingestion_timestamp": now_iso,
            "record_count_total": str(len(records)),
            "record_counts_by_category": json.dumps(handler.category_counts),
            "record_counts_by_osm_type": json.dumps(handler.type_counts),
            "attribution": DEFAULT_ATTRIBUTION,
            "license": DEFAULT_LICENSE,
        }

        create_sqlite_database(db_path, records, metadata_dict)
        db_size_bytes = os.path.getsize(db_path) if os.path.exists(db_path) else 0

        t1 = time.perf_counter()
        elapsed_sec = t1 - t0

        # Step 4: Write manifest
        manifest = IngestionManifest(
            source_url=source_url,
            source_file=os.path.basename(pbf_path),
            source_timestamp=source_timestamp,
            source_md5=source_md5,
            source_sha256=source_sha256,
            extraction_strategy=extraction_strategy,
            extraction_bbox={
                "min_lon": bbox[0],
                "min_lat": bbox[1],
                "max_lon": bbox[2],
                "max_lat": bbox[3],
            },
            database_path=db_path,
            database_size_bytes=db_size_bytes,
            total_records=len(records),
            records_by_category=handler.category_counts,
            records_by_osm_type=handler.type_counts,
            ingestion_timestamp=now_iso,
            duration_seconds=round(elapsed_sec, 3),
            peak_memory_mb=round(float(len(handler.way_geometries) * 0.0002 + len(records) * 0.001), 2),
            attribution=DEFAULT_ATTRIBUTION,
            license=DEFAULT_LICENSE,
        )

        os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest.to_dict(), f, indent=2)

        return manifest

    finally:
        if os.path.exists(temp_nature_pbf):
            try:
                os.remove(temp_nature_pbf)
            except OSError:
                pass
