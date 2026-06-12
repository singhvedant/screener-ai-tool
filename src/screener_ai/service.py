"""High-level facade over :class:`~screener_ai.client.ScreenerClient`.

``ScreenerService`` is the only thing the CLI / MCP server should call. It
fetches raw HTML/JSON via the client, parses it with :mod:`screener_ai.parsers`,
computes technical indicators via :mod:`screener_ai.indicators`, and caches
company page HTML per symbol (FIFO, max 8 entries).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .auth import DEFAULT_STATE_DIR
from .client import ScreenerClient
from .exceptions import ScreenerError, NotFoundError
from .indicators import compute_analysis
from .models import (
    CompanyOverview,
    CompanyRef,
    CorporateDocs,
    FinancialTable,
    FullSnapshot,
    PeerComparison,
    PriceHistory,
    SearchResult,
    ShareholdingPattern,
    TechnicalAnalysis,
)
from .parsers import (
    parse_chart,
    parse_company_ref,
    parse_documents,
    parse_financial_table,
    parse_overview,
    parse_peers_table,
    parse_shareholding,
)

logger = logging.getLogger("screener_ai.service")

_VALID_STATEMENTS = {"quarters", "profit-loss", "balance-sheet", "cash-flow", "ratios"}

_PAGE_CACHE_SIZE = 8


class ScreenerService:
    """High-level async facade for working with screener.in data."""

    def __init__(self, client: ScreenerClient | None = None) -> None:
        self._client = client or ScreenerClient()
        self._owns_client = client is None
        self._ref_cache: dict[str, CompanyRef] = {}
        self._id_cache: dict[str, int] = {}
        # FIFO cache: symbol -> (consolidated_flag, html)
        self._page_cache: dict[str, str] = {}
        self._page_cache_order: list[str] = []

    async def __aenter__(self) -> "ScreenerService":
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        if self._owns_client:
            await self._client.__aexit__(*exc_info)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    async def login(self, email: str, password: str) -> bool:
        return await self._client.login(email, password)

    def auth_status(self) -> dict:
        return {
            "authenticated": self._client.is_authenticated,
            "state_dir": str(DEFAULT_STATE_DIR),
        }

    # ------------------------------------------------------------------
    # Page cache helpers
    # ------------------------------------------------------------------
    def _cache_get(self, symbol: str) -> str | None:
        return self._page_cache.get(symbol.upper())

    def _cache_put(self, symbol: str, html: str) -> None:
        key = symbol.upper()
        if key in self._page_cache:
            self._page_cache_order.remove(key)
        elif len(self._page_cache_order) >= _PAGE_CACHE_SIZE:
            oldest = self._page_cache_order.pop(0)
            self._page_cache.pop(oldest, None)
        self._page_cache[key] = html
        self._page_cache_order.append(key)

    async def _company_html(self, symbol: str, consolidated: bool = True) -> str:
        cached = self._cache_get(symbol)
        if cached is not None:
            return cached
        html = await self._client.company_html(symbol, consolidated=consolidated)
        self._cache_put(symbol, html)
        return html

    # ------------------------------------------------------------------
    # Search / resolve
    # ------------------------------------------------------------------
    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        results = await self._client.search(query)
        return results[:limit]

    async def _search_match(self, symbol: str) -> SearchResult | None:
        """Find the best search hit for a symbol (exact match preferred)."""
        results = await self._client.search(symbol)
        for result in results:
            if result.symbol and result.symbol.upper() == symbol.upper():
                return result
        return results[0] if results else None

    async def resolve_id(self, symbol: str) -> int:
        """Resolve just the numeric company id (search only — no page fetch).

        Much cheaper than resolve(); enough for chart/price endpoints.
        """
        key = symbol.upper()
        if key in self._ref_cache:
            return self._ref_cache[key].company_id
        if key in self._id_cache:
            return self._id_cache[key]
        match = await self._search_match(symbol)
        if match is None:
            raise NotFoundError(f"No screener.in match for symbol {symbol!r}")
        self._id_cache[key] = match.id
        return match.id

    async def resolve(self, symbol: str) -> CompanyRef:
        key = symbol.upper()
        if key in self._ref_cache:
            return self._ref_cache[key]

        match = await self._search_match(symbol)
        if match is None:
            raise NotFoundError(f"No screener.in match for symbol {symbol!r}")

        resolved_symbol = match.symbol if match.symbol else symbol

        html = await self._company_html(resolved_symbol)
        ref = parse_company_ref(html, resolved_symbol)
        self._ref_cache[key] = ref
        self._ref_cache[resolved_symbol.upper()] = ref
        return ref

    # ------------------------------------------------------------------
    # Data accessors
    # ------------------------------------------------------------------
    async def price_history(self, symbol: str, days: int = 365) -> PriceHistory:
        company_id = await self.resolve_id(symbol)
        payload = await self._client.chart(company_id, days=days)
        return parse_chart(payload, symbol.upper(), days)

    async def overview(self, symbol: str) -> CompanyOverview:
        html = await self._company_html(symbol)
        return parse_overview(html, symbol.upper())

    async def financials(self, symbol: str, statement: str = "profit-loss") -> FinancialTable:
        if statement not in _VALID_STATEMENTS:
            raise ValueError(
                f"Unknown statement {statement!r}; expected one of {sorted(_VALID_STATEMENTS)}"
            )
        html = await self._company_html(symbol)
        table = parse_financial_table(html, statement)
        if table is None:
            raise ScreenerError(f"Could not find {statement!r} table for {symbol!r}")
        return table

    async def shareholding(self, symbol: str) -> ShareholdingPattern:
        html = await self._company_html(symbol)
        pattern = parse_shareholding(html)
        if pattern is None:
            return ShareholdingPattern(quarterly=None, yearly=None)
        return pattern

    async def peers(self, symbol: str) -> PeerComparison:
        ref = await self.resolve(symbol)
        if ref.warehouse_id is None:
            return PeerComparison(symbol=symbol.upper(), peers=[], median=None)
        fragment = await self._client.peers_html(ref.warehouse_id)
        return parse_peers_table(fragment, symbol.upper())

    async def documents(self, symbol: str) -> CorporateDocs:
        html = await self._company_html(symbol)
        return parse_documents(html, symbol.upper())

    async def technical(
        self, symbol: str, days: int = 365, include_series: bool = False
    ) -> TechnicalAnalysis:
        history = await self.price_history(symbol, days=days)
        return compute_analysis(symbol.upper(), history, include_series=include_series)

    # ------------------------------------------------------------------
    # Snapshot
    # ------------------------------------------------------------------
    async def snapshot(self, symbol: str, days: int = 365) -> FullSnapshot:
        # Ensure the company page is fetched (and cached) before the
        # concurrent tasks below so they all hit the cache.
        await self._company_html(symbol)

        results = await asyncio.gather(
            self.overview(symbol),
            self.financials(symbol, "quarters"),
            self.financials(symbol, "profit-loss"),
            self.financials(symbol, "balance-sheet"),
            self.financials(symbol, "cash-flow"),
            self.financials(symbol, "ratios"),
            self.shareholding(symbol),
            self.peers(symbol),
            self.documents(symbol),
            self.technical(symbol, days=days),
            return_exceptions=True,
        )

        names = [
            "overview",
            "quarters",
            "profit_loss",
            "balance_sheet",
            "cash_flow",
            "ratios",
            "shareholding",
            "peers",
            "documents",
            "technical",
        ]

        values: dict[str, Any] = {}
        for name, result in zip(names, results):
            if isinstance(result, Exception):
                logger.warning("snapshot(%s): %s failed: %s", symbol, name, result)
                values[name] = None
            else:
                values[name] = result

        overview = values["overview"]
        if overview is None:
            # overview is required by FullSnapshot; re-raise the original
            # error if we have nothing usable.
            raise ScreenerError(f"Failed to build snapshot for {symbol!r}: overview unavailable")

        return FullSnapshot(
            overview=overview,
            quarters=values["quarters"],
            profit_loss=values["profit_loss"],
            balance_sheet=values["balance_sheet"],
            cash_flow=values["cash_flow"],
            ratios=values["ratios"],
            shareholding=values["shareholding"],
            peers=values["peers"],
            documents=values["documents"],
            technical=values["technical"],
        )


__all__ = ["ScreenerService"]
