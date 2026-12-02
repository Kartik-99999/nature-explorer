#!/usr/bin/env python3
"""CLI executable for regional OSM PBF ingestion in Nature Explorer.

Usage:
    python3 scripts/ingest_regional_pbf.py [options]

Options:
    --pbf-path PATH       Input OSM PBF file (default: data/osm/extracts/kalka_morni_smart.osm.pbf)
    --db-path PATH        Output SQLite database (default: data/osm/indexed/kalka_morni_nature.db)
    --manifest-path PATH  Output JSON manifest (default: data/osm/indexed/manifest.json)
    --strategy STRATEGY   Extraction strategy ('smart' or 'complete_ways', default: smart)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.regional_ingestion import (
    DEFAULT_BBOX,
    DEFAULT_SOURCE_MD5,
    DEFAULT_SOURCE_SHA256,
    DEFAULT_SOURCE_TIMESTAMP,
    DEFAULT_SOURCE_URL,
    ingest_regional_pbf,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ingest regional OpenStreetMap PBF extract into Nature Explorer SQLite index."
    )
    parser.add_argument(
        "--pbf-path",
        default="data/osm/extracts/kalka_morni_smart.osm.pbf",
        help="Path to input PBF extract",
    )
    parser.add_argument(
        "--db-path",
        default="data/osm/indexed/kalka_morni_nature.db",
        help="Path to output SQLite database",
    )
    parser.add_argument(
        "--manifest-path",
        default="data/osm/indexed/manifest.json",
        help="Path to output manifest JSON",
    )
    parser.add_argument(
        "--strategy",
        default="smart",
        choices=["smart", "complete_ways"],
        help="Extraction strategy used for PBF",
    )

    args = parser.parse_args()

    print(f"Starting regional OSM PBF ingestion...")
    print(f"  Input PBF:  {args.pbf_path}")
    print(f"  Output DB:  {args.db_path}")
    print(f"  Manifest:   {args.manifest_path}")
    print(f"  Strategy:   {args.strategy}")

    try:
        manifest = ingest_regional_pbf(
            pbf_path=args.pbf_path,
            db_path=args.db_path,
            manifest_path=args.manifest_path,
            extraction_strategy=args.strategy,
        )
        print("\nIngestion completed successfully!")
        print(f"  Total records:      {manifest.total_records}")
        print(f"  By OSM type:        {manifest.records_by_osm_type}")
        print(f"  By category:        {manifest.records_by_category}")
        print(f"  Database size:      {manifest.database_size_bytes:,} bytes")
        print(f"  Execution duration: {manifest.duration_seconds:.2f} s")
        print(f"  Manifest saved:     {args.manifest_path}")
        return 0
    except Exception as exc:
        print(f"\nIngestion failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
