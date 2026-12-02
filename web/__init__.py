"""Nature Explorer standalone Starlette HTTP API and web platform."""

from __future__ import annotations

from typing import Any

__all__ = ["app", "create_app"]


def __getattr__(name: str) -> Any:
    # Defer importing web.api until accessed so `python3 -m web.api` avoids
    # runpy's sys.modules pre-import RuntimeWarning.
    if name in __all__:
        from web import api as _api

        return getattr(_api, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
