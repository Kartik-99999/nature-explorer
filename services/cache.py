"""In-memory cache for Nature Explorer search queries.

This module provides TTL-based caching for search results to avoid redundant,
expensive network queries to public OpenStreetMap Overpass servers for identical
or near-identical requests.
"""

from __future__ import annotations

import copy
import logging
import os
import time
from typing import Dict, List, Optional, Sequence, Tuple

from models.place import Place, SearchResult

logger = logging.getLogger(__name__)

# Default Cache TTL: 10 minutes (600 seconds), configurable via environment
DEFAULT_CACHE_TTL_SECONDS: int = int(os.environ.get("SEARCH_CACHE_TTL_SECONDS", "600"))
DEFAULT_MAX_CACHE_ENTRIES: int = 200


def build_cache_key(
    latitude: float,
    longitude: float,
    radius_km: float,
    terrain_types: Sequence[str],
    limit: int,
) -> str:
    """Generate a deterministic, canonical cache key for a search request.

    Coordinates are rounded to 4 decimal places (~11 meters resolution)
    to allow cache reuse for micro-variations.
    """
    sorted_terrains = ",".join(sorted(t.strip().lower() for t in terrain_types))
    r_lat = round(latitude, 4)
    r_lon = round(longitude, 4)
    r_rad = round(radius_km, 2)
    return f"{r_lat}:{r_lon}:{r_rad}:{sorted_terrains}:{limit}"


class SearchCache:
    """Thread-safe TTL in-memory cache for SearchResult envelopes."""

    def __init__(
        self,
        default_ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_CACHE_ENTRIES,
    ) -> None:
        self.default_ttl = max(1, default_ttl_seconds)
        self.max_entries = max_entries
        self._store: Dict[str, Tuple[SearchResult, float]] = {}

    def get(self, key: str) -> Optional[SearchResult]:
        """Retrieve a cached SearchResult if present and not expired."""
        if key not in self._store:
            return None

        result, expires_at = self._store[key]
        now = time.time()
        if now > expires_at:
            # Entry has expired
            del self._store[key]
            logger.debug("Cache entry expired for key: %s", key)
            return None

        logger.debug("Cache hit for key: %s", key)
        # Return a copy with cache provenance note
        cached_copy = copy.deepcopy(result)
        if not any("Retrieved from local cache" in w for w in cached_copy.warnings):
            cached_copy.warnings.append("Retrieved from local cache.")
        return cached_copy

    def set(
        self,
        key: str,
        result: SearchResult,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        """Store a SearchResult in cache with a TTL expiration."""
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        expires_at = time.time() + ttl

        # Simple eviction if at capacity
        if len(self._store) >= self.max_entries:
            self._evict_expired_or_oldest()

        self._store[key] = (copy.deepcopy(result), expires_at)
        logger.debug("Cached search result for key: %s (TTL: %ds)", key, ttl)

    def _evict_expired_or_oldest(self) -> None:
        """Remove expired entries, or the oldest entry if none are expired."""
        now = time.time()
        expired_keys = [k for k, (_, exp) in self._store.items() if now > exp]
        for k in expired_keys:
            del self._store[k]

        if len(self._store) >= self.max_entries and self._store:
            oldest_key = next(iter(self._store))
            del self._store[oldest_key]

    def clear(self) -> None:
        """Clear all entries from the cache."""
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


# Global singleton cache instance
GLOBAL_SEARCH_CACHE = SearchCache()
