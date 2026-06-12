"""MCP server exposing screener.in company data as tools for LLM agents.

Run via ``screener serve`` (stdio or streamable-http transport) or directly
with ``python -m screener_ai.mcp_server``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from screener_ai.exceptions import ScreenerError
from screener_ai.service import ScreenerService

logger = logging.getLogger("screener_ai.mcp_server")

mcp = FastMCP(
    "screener",
    instructions=(
        "Tools for looking up NSE/BSE listed Indian company data scraped from "
        "screener.in: search, fundamentals, technicals, peers, shareholding, "
        "corporate documents, and full snapshots. Symbols are NSE/BSE tickers "
        "such as RELIANCE, TCS, INFY, HDFCBANK. Anonymous access is rate "
        "limited fairly aggressively by screener.in; if you hit rate-limit "
        "errors, call screener_login with a screener.in email/password to "
        "obtain an authenticated session with higher limits."
    ),
)

_service_instance: ScreenerService | None = None


def _service() -> ScreenerService:
    """Return the shared :class:`ScreenerService`, creating it on first use."""
    global _service_instance
    if _service_instance is None:
        _service_instance = ScreenerService()
    return _service_instance


def _error_dict(exc: ScreenerError) -> dict[str, Any]:
    return {"error": str(exc), "error_type": type(exc).__name__}


@mcp.tool()
async def screener_login(email: str, password: str) -> dict[str, Any]:
    """Log in to screener.in and persist the session for future requests.

    Use this if other tools start returning RateLimitError-type errors:
    anonymous access to screener.in is throttled to roughly 50 page views
    per day, while an authenticated session gets a much higher limit. The
    session is saved to disk and reused by subsequent calls.

    Args:
        email: screener.in account email address.
        password: screener.in account password.

    Returns:
        ``{"success": bool}`` on completion, or an error dict on failure.
    """
    service = _service()
    try:
        ok = await service.login(email, password)
        return {"success": ok}
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_auth_status() -> dict[str, Any]:
    """Report whether this server currently has an authenticated screener.in session.

    Returns:
        ``{"authenticated": bool, "state_dir": str}``.
    """
    service = _service()
    try:
        return service.auth_status()
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_search(query: str, limit: int = 10) -> dict[str, Any]:
    """Search screener.in for companies by name or ticker symbol.

    Use this to discover the correct NSE/BSE symbol (e.g. RELIANCE, TCS,
    INFY) before calling the other tools, which expect an exact symbol.

    Args:
        query: Company name or partial ticker, e.g. "Reliance" or "TCS".
        limit: Maximum number of results to return (default 10).

    Returns:
        ``{"results": [{"id", "name", "url", "symbol"}, ...]}``.
    """
    service = _service()
    try:
        results = await service.search(query, limit=limit)
        return {"results": [r.model_dump(mode="json") for r in results]}
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_price(symbol: str, days: int = 365, limit: int = 0) -> dict[str, Any]:
    """Get historical daily price data (close, 50/200-day moving averages, volume).

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".
        days: Number of days of history to fetch. One of 30, 90, 180, 365,
            1095, 1825, 3652, 10000 (default 365).
        limit: If > 0, only return the most recent ``limit`` data points.
            ``0`` (the default) returns the full history.

    Returns:
        A ``PriceHistory`` dict: ``{"symbol", "days", "points": [...]}``
        where each point has ``date, close, dma50, dma200, volume,
        delivery_pct``.
    """
    service = _service()
    try:
        history = await service.price_history(symbol, days=days)
        data = history.model_dump(mode="json")
        if limit:
            data["points"] = data["points"][-limit:]
        return data
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_overview(symbol: str) -> dict[str, Any]:
    """Get a company overview: sector, industry, key ratios, and pros/cons.

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".

    Returns:
        A ``CompanyOverview`` dict including ``ref``, ``about``, ``website``,
        ``sector``, ``industry``, ``ratios`` (market cap, P/E, ROE, ROCE,
        etc.), ``pros``, and ``cons``.
    """
    service = _service()
    try:
        ov = await service.overview(symbol)
        return ov.model_dump(mode="json")
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_fundamentals(symbol: str, statement: str = "profit-loss") -> dict[str, Any]:
    """Get a financial statement table for a company.

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".
        statement: Which statement to fetch. One of "quarters",
            "profit-loss", "balance-sheet", "cash-flow", "ratios"
            (default "profit-loss").

    Returns:
        A ``FinancialTable`` dict: ``{"kind", "columns", "rows"}`` where
        ``columns`` are period labels and ``rows`` maps each metric name to
        a list of raw string values aligned with ``columns``.
    """
    service = _service()
    try:
        table = await service.financials(symbol, statement=statement)
        return table.model_dump(mode="json")
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_technical(
    symbol: str, days: int = 365, include_series: bool = False
) -> dict[str, Any]:
    """Get a technical analysis snapshot: SMA, EMA, RSI, MACD, Bollinger Bands, and signals.

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".
        days: Number of days of price history to base the analysis on
            (default 365).
        include_series: If True, also include full date-aligned indicator
            series (can be large); otherwise only the latest snapshot
            values and qualitative signals are returned.

    Returns:
        A ``TechnicalAnalysis`` dict with ``snapshot`` (latest sma/ema/rsi14/
        macd/bollinger values plus a ``signals`` dict like
        ``{"rsi": "neutral", "macd": "bullish_crossover", "trend":
        "below_dma200"}``) and optionally ``series``.
    """
    service = _service()
    try:
        analysis = await service.technical(symbol, days=days, include_series=include_series)
        return analysis.model_dump(mode="json")
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_peers(symbol: str) -> dict[str, Any]:
    """Get the peer comparison table for a company (similar companies in its sector).

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".

    Returns:
        A ``PeerComparison`` dict: ``{"symbol", "peers": [...], "median"}``
        where each peer row has ``name, symbol, cmp, pe, market_cap,
        div_yield, np_qtr, qtr_profit_var, sales_qtr, qtr_sales_var, roce``.
    """
    service = _service()
    try:
        comparison = await service.peers(symbol)
        return comparison.model_dump(mode="json")
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_shareholding(symbol: str) -> dict[str, Any]:
    """Get the shareholding pattern (promoters, FIIs, DIIs, public, etc.) for a company.

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".

    Returns:
        A ``ShareholdingPattern`` dict with ``quarterly`` and ``yearly``
        ``FinancialTable``-shaped tables (each may be ``null``).
    """
    service = _service()
    try:
        pattern = await service.shareholding(symbol)
        return pattern.model_dump(mode="json")
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_events(symbol: str) -> dict[str, Any]:
    """Get all corporate documents for a company: announcements, annual reports, credit ratings, and concalls.

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".

    Returns:
        A ``CorporateDocs`` dict: ``{"symbol", "announcements",
        "annual_reports", "credit_ratings", "concalls"}``, each a list of
        ``{"title", "url", "date", "kind"}``.
    """
    service = _service()
    try:
        docs = await service.documents(symbol)
        return docs.model_dump(mode="json")
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_news(symbol: str) -> dict[str, Any]:
    """Get recent news-style items for a company: announcements, credit ratings, and concalls.

    This is a filtered view of :func:`screener_events` that omits annual
    reports, useful for "what's new" style queries.

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".

    Returns:
        ``{"symbol", "announcements", "credit_ratings", "concalls"}``, each
        a list of ``{"title", "url", "date", "kind"}``.
    """
    service = _service()
    try:
        docs = await service.documents(symbol)
        return {
            "symbol": docs.symbol,
            "announcements": [d.model_dump(mode="json") for d in docs.announcements],
            "credit_ratings": [d.model_dump(mode="json") for d in docs.credit_ratings],
            "concalls": [d.model_dump(mode="json") for d in docs.concalls],
        }
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_snapshot(symbol: str, days: int = 365) -> dict[str, Any]:
    """Get a full snapshot of everything known about a company in one call.

    Combines overview, all financial statements, shareholding pattern,
    peer comparison, corporate documents, and a technical snapshot. Useful
    for a single comprehensive research request, but larger than the
    individual tool responses.

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".
        days: Number of days of price history to use for the technical
            snapshot (default 365).

    Returns:
        A ``FullSnapshot`` dict with keys ``overview, quarters, profit_loss,
        balance_sheet, cash_flow, ratios, shareholding, peers, documents,
        technical``.
    """
    service = _service()
    try:
        full = await service.snapshot(symbol, days=days)
        return full.model_dump(mode="json")
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_bulk(
    symbols: list[str],
    dataset: str = "price",
    days: int = 365,
    concurrency: int = 8,
) -> dict[str, Any]:
    """Fetch the same dataset for multiple companies concurrently.

    Args:
        symbols: List of NSE/BSE ticker symbols, e.g. ["RELIANCE", "TCS",
            "INFY"].
        dataset: Which dataset to fetch per symbol. One of "price",
            "overview", "technical", "financials", "snapshot" (default
            "price").
        days: Number of days of price history, where applicable (default
            365).
        concurrency: Maximum number of concurrent requests (default 8).

    Returns:
        ``{"results": {symbol: <dataset dict> | {"error": str}}}``. Per-symbol
        failures are reported inline rather than raising.
    """
    from screener_ai.bulk import bulk_fetch

    service = _service()
    try:
        results = await bulk_fetch(
            service, symbols, dataset=dataset, days=days, concurrency=concurrency
        )
        dumped: dict[str, Any] = {}
        for symbol, value in results.items():
            if hasattr(value, "model_dump"):
                dumped[symbol] = value.model_dump(mode="json")
            else:
                dumped[symbol] = value
        return {"results": dumped}
    except ScreenerError as exc:
        return _error_dict(exc)


@mcp.tool()
async def screener_export(
    symbol: str, what: str = "snapshot", fmt: str = "json", out_path: str = ""
) -> dict[str, Any]:
    """Export company data to a file on disk (JSON, CSV, or parquet).

    Args:
        symbol: NSE/BSE ticker symbol, e.g. "RELIANCE", "TCS", "INFY".
        what: Which data to export. One of "price", "fundamentals",
            "snapshot" (default "snapshot").
        fmt: Output file format. One of "json", "csv", "parquet" (default
            "json").
        out_path: Destination file path. If empty, defaults to
            ``"<symbol>_<what>.<fmt>"`` in the current working directory.

    Returns:
        ``{"path": str}`` with the path the file was written to.
    """
    from screener_ai.export import export_data

    service = _service()
    try:
        if what == "price":
            data: Any = await service.price_history(symbol, days=365)
        elif what == "fundamentals":
            data = await service.financials(symbol)
        elif what == "snapshot":
            data = await service.snapshot(symbol)
        else:
            return {
                "error": f"Invalid what={what!r}; expected price, fundamentals, or snapshot",
                "error_type": "ValueError",
            }

        path = Path(out_path) if out_path else Path(f"{symbol}_{what}.{fmt}")
        result_path = export_data(data, path, fmt=fmt)
        return {"path": str(result_path)}
    except ScreenerError as exc:
        return _error_dict(exc)


def run_stdio() -> None:
    """Run the MCP server over stdio (for use as an MCP client subprocess)."""
    mcp.run(transport="stdio")


def run_http(host: str = "127.0.0.1", port: int = 8631) -> None:
    """Run the MCP server over streamable HTTP at ``http://host:port``."""
    mcp.settings.host = host
    mcp.settings.port = port
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    run_stdio()
