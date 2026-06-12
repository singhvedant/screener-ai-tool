"""Bulk fetch helpers for running a dataset across many symbols concurrently."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from .service import ScreenerService

logger = logging.getLogger("screener_ai.bulk")

_DATASETS = {"price", "overview", "technical", "financials", "snapshot"}


async def _fetch_one(service: ScreenerService, symbol: str, dataset: str, days: int) -> Any:
    if dataset == "price":
        return await service.price_history(symbol, days=days)
    if dataset == "overview":
        return await service.overview(symbol)
    if dataset == "technical":
        return await service.technical(symbol, days=days)
    if dataset == "financials":
        return await service.financials(symbol)
    if dataset == "snapshot":
        return await service.snapshot(symbol, days=days)
    raise ValueError(f"Unknown dataset {dataset!r}; expected one of {sorted(_DATASETS)}")


async def bulk_fetch(
    service: ScreenerService,
    symbols: list[str],
    dataset: str = "price",
    days: int = 365,
    concurrency: int = 8,
    on_progress: Callable[[str, bool], None] | None = None,
) -> dict[str, Any]:
    """Fetch ``dataset`` for each symbol concurrently (semaphore-bounded).

    Returns ``{symbol: model | {"error": str}}``. Never raises for individual
    symbol failures; the only way this raises is for an invalid ``dataset``.
    """
    if dataset not in _DATASETS:
        raise ValueError(f"Unknown dataset {dataset!r}; expected one of {sorted(_DATASETS)}")

    semaphore = asyncio.Semaphore(max(1, concurrency))
    results: dict[str, Any] = {}

    async def _run(symbol: str) -> None:
        async with semaphore:
            try:
                value = await _fetch_one(service, symbol, dataset, days)
                results[symbol] = value
                if on_progress is not None:
                    on_progress(symbol, True)
            except Exception as exc:  # noqa: BLE001 - intentional catch-all
                logger.warning("bulk_fetch: %s failed for %s: %s", dataset, symbol, exc)
                results[symbol] = {"error": str(exc)}
                if on_progress is not None:
                    on_progress(symbol, False)

    await asyncio.gather(*(_run(symbol) for symbol in symbols))
    return results


__all__ = ["bulk_fetch"]
