"""Global pytest configuration and fixtures."""

import pytest
from services.cache import GLOBAL_SEARCH_CACHE
from services.nature_fast_adapter import GLOBAL_NATURE_FAST_ENGINE


@pytest.fixture(autouse=True)
def reset_global_search_cache():
    """Ensure a clean in-memory search cache and circuit breaker for every unit test."""
    GLOBAL_SEARCH_CACHE.clear()
    GLOBAL_NATURE_FAST_ENGINE.cache._l1.clear()
    GLOBAL_NATURE_FAST_ENGINE.cache._l2.clear()
    GLOBAL_NATURE_FAST_ENGINE.breaker._state = "CLOSED"
    GLOBAL_NATURE_FAST_ENGINE.breaker._consecutive_failures = 0
    GLOBAL_NATURE_FAST_ENGINE.breaker._opened_at = None
    GLOBAL_NATURE_FAST_ENGINE.breaker._probe_in_flight = False
    yield
    GLOBAL_SEARCH_CACHE.clear()
    GLOBAL_NATURE_FAST_ENGINE.cache._l1.clear()
    GLOBAL_NATURE_FAST_ENGINE.cache._l2.clear()
    GLOBAL_NATURE_FAST_ENGINE.breaker._state = "CLOSED"
    GLOBAL_NATURE_FAST_ENGINE.breaker._consecutive_failures = 0
    GLOBAL_NATURE_FAST_ENGINE.breaker._opened_at = None
    GLOBAL_NATURE_FAST_ENGINE.breaker._probe_in_flight = False
