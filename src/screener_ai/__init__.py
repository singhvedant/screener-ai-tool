"""screener_ai: async screener.in scraper, MCP server, and CLI for NSE/BSE stock data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import exceptions, models
from .client import ScreenerClient

__version__ = "0.1.0"

__all__ = [
    "ScreenerClient",
    "ScreenerService",
    "exceptions",
    "models",
    "__version__",
]

if TYPE_CHECKING:
    from .service import ScreenerService


def __getattr__(name: str) -> Any:
    """Lazily import :class:`ScreenerService` from ``screener_ai.service``."""
    if name == "ScreenerService":
        from .service import ScreenerService

        return ScreenerService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
