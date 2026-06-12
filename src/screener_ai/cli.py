"""Command-line interface for screener_ai.

Built with typer + rich. Entry point: ``screener`` (see ``pyproject.toml``).
"""

import asyncio
import functools
import json
import logging
import os
from pathlib import Path
from typing import Annotated, Any, Awaitable, Callable, Optional, TypeVar

import typer
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table

from screener_ai.exceptions import (
    AuthenticationError,
    NotFoundError,
    ParseError,
    RateLimitError,
    ScreenerError,
)
from screener_ai.client import ScreenerClient
from screener_ai.export import export_data
from screener_ai.service import ScreenerService

app = typer.Typer(
    name="screener",
    help="Async CLI for screener.in NSE/BSE company data, fundamentals, "
    "technicals, and more.",
    no_args_is_help=True,
)

console = Console()
err_console = Console(stderr=True)

logger = logging.getLogger("screener_ai.cli")

T = TypeVar("T")

JsonOption = Annotated[
    bool,
    typer.Option("--json", help="Output raw JSON instead of a formatted table."),
]
DaysOption = Annotated[
    int,
    typer.Option("--days", help="Number of days of price history to consider."),
]
ConsolidatedOption = Annotated[
    bool,
    typer.Option(
        "--consolidated/--standalone",
        help="Use consolidated (default) or standalone financials.",
    ),
]
VerboseOption = Annotated[
    int,
    typer.Option("-v", "--verbose", count=True, help="Increase logging verbosity."),
]


@app.callback()
def main(verbose: VerboseOption = 0) -> None:
    """screener: NSE/BSE company data via screener.in."""
    level = logging.WARNING
    if verbose == 1:
        level = logging.INFO
    elif verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")


def run_async(coro_func: Callable[..., Awaitable[T]]) -> Callable[..., T]:
    """Wrap an async function so it can be used as a typer command callback."""

    @functools.wraps(coro_func)
    def wrapper(*args: Any, **kwargs: Any) -> T:
        return asyncio.run(coro_func(*args, **kwargs))

    return wrapper


def handle_errors(func: Callable[..., T]) -> Callable[..., T]:
    """Catch ScreenerError subclasses, print a friendly message, and exit(1).

    Async-aware: when wrapping a coroutine function the try/except must live
    inside the coroutine, otherwise the error surfaces inside asyncio.run()
    after this wrapper has already returned.
    """
    if asyncio.iscoroutinefunction(func):

        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> T:
            try:
                return await func(*args, **kwargs)
            except ScreenerError as exc:
                _report_error(exc)

        return async_wrapper  # type: ignore[return-value]

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> T:
        try:
            return func(*args, **kwargs)
        except ScreenerError as exc:
            _report_error(exc)

    return wrapper


def _report_error(exc: ScreenerError) -> None:
    """Print a friendly message for a ScreenerError and exit(1)."""
    if isinstance(exc, AuthenticationError):
        err_console.print(f"[bold red]Authentication error:[/bold red] {exc}")
        err_console.print(
            "[yellow]Hint:[/yellow] try running [bold]screener login[/bold] "
            "to authenticate."
        )
    elif isinstance(exc, RateLimitError):
        err_console.print(f"[bold red]Rate limited:[/bold red] {exc}")
        if exc.retry_after:
            err_console.print(
                f"[yellow]Hint:[/yellow] retry after {exc.retry_after:.0f}s, "
                "or run [bold]screener login[/bold] to raise your rate limits."
            )
        else:
            err_console.print(
                "[yellow]Hint:[/yellow] run [bold]screener login[/bold] "
                "to raise your rate limits."
            )
    elif isinstance(exc, NotFoundError):
        err_console.print(f"[bold red]Not found:[/bold red] {exc}")
    elif isinstance(exc, ParseError):
        err_console.print(f"[bold red]Parse error:[/bold red] {exc}")
    else:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
    raise typer.Exit(1) from exc


def print_json(data: Any) -> None:
    """Print a pydantic model (or list of models / dicts) as JSON."""
    if isinstance(data, list):
        payload: Any = [_dump(item) for item in data]
    else:
        payload = _dump(data)
    console.print_json(json.dumps(payload, default=str))


def _dump(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return obj


# ---------------------------------------------------------------------------
# auth commands
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def login(
    email: Annotated[
        Optional[str],
        typer.Option("--email", help="Account email (or set SCREENER_EMAIL)."),
    ] = None,
) -> None:
    """Log in to screener.in and persist the session for future requests."""
    email = email or os.environ.get("SCREENER_EMAIL")
    if not email:
        email = typer.prompt("Email")

    password = os.environ.get("SCREENER_PASSWORD")
    if not password:
        password = typer.prompt("Password", hide_input=True)

    async with ScreenerService() as service:
        ok = await service.login(email, password)
    if ok:
        console.print("[bold green]Login successful.[/bold green] Session saved.")
    else:
        err_console.print("[bold red]Login failed.[/bold red] Check your credentials.")
        raise typer.Exit(1)


@app.command()
@handle_errors
def logout() -> None:
    """Clear the saved session."""
    client = ScreenerClient()
    client.logout()
    console.print("[bold green]Logged out.[/bold green] Session cleared.")


@app.command("auth-status")
@handle_errors
def auth_status(json_out: JsonOption = False) -> None:
    """Show whether a session is currently authenticated."""
    service = ScreenerService()
    status = service.auth_status()
    if json_out:
        console.print_json(json.dumps(status, default=str))
        return

    table = Table(title="Authentication status")
    table.add_column("Field")
    table.add_column("Value")
    for key, value in status.items():
        table.add_row(str(key), str(value))
    console.print(table)


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def search(
    query: Annotated[str, typer.Argument(help="Company name or symbol to search for.")],
    limit: Annotated[int, typer.Option("--limit", help="Max results to show.")] = 10,
    json_out: JsonOption = False,
) -> None:
    """Search for companies by name or symbol."""
    async with ScreenerService() as service:
        results = await service.search(query, limit=limit)

    if json_out:
        print_json(results)
        return

    table = Table(title=f"Search results for {query!r}")
    table.add_column("Symbol")
    table.add_column("Name")
    table.add_column("ID", justify="right")
    table.add_column("URL")
    for r in results:
        table.add_row(r.symbol or "-", r.name, str(r.id), r.url)
    console.print(table)


# ---------------------------------------------------------------------------
# price
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def price(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    days: DaysOption = 365,
    limit: Annotated[
        int, typer.Option("--limit", help="Number of latest rows to show.")
    ] = 30,
    json_out: JsonOption = False,
) -> None:
    """Show recent price history (close, DMA50, DMA200, volume)."""
    async with ScreenerService() as service:
        history = await service.price_history(symbol, days=days)

    if json_out:
        print_json(history)
        return

    points = history.points[-limit:] if limit else history.points
    table = Table(title=f"{history.symbol} price history (last {len(points)} of {len(history.points)})")
    table.add_column("Date")
    table.add_column("Close", justify="right")
    table.add_column("DMA50", justify="right")
    table.add_column("DMA200", justify="right")
    table.add_column("Volume", justify="right")
    for p in points:
        table.add_row(
            str(p.date),
            _fmt_num(p.close),
            _fmt_num(p.dma50),
            _fmt_num(p.dma200),
            _fmt_num(p.volume, decimals=0),
        )
    console.print(table)


def _fmt_num(value: float | int | None, decimals: int = 2) -> str:
    if value is None:
        return "-"
    if decimals == 0:
        return f"{value:,.0f}"
    return f"{value:,.{decimals}f}"


# ---------------------------------------------------------------------------
# fundamentals
# ---------------------------------------------------------------------------

VALID_STATEMENTS = ["quarters", "profit-loss", "balance-sheet", "cash-flow", "ratios"]


@app.command()
@run_async
@handle_errors
async def fundamentals(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    statement: Annotated[
        str,
        typer.Option(
            "--statement",
            help="One of: " + ", ".join(VALID_STATEMENTS),
        ),
    ] = "profit-loss",
    json_out: JsonOption = False,
) -> None:
    """Show a financial statement (profit-loss, quarters, balance-sheet, cash-flow, ratios)."""
    async with ScreenerService() as service:
        table_data = await service.financials(symbol, statement=statement)

    if json_out:
        print_json(table_data)
        return

    print_financial_table(table_data, title=f"{symbol} - {table_data.kind}")


def print_financial_table(table_data: Any, title: str) -> None:
    columns = table_data.columns[-12:]
    offset = len(table_data.columns) - len(columns)

    table = Table(title=title)
    table.add_column("Metric")
    for col in columns:
        table.add_column(col, justify="right")

    for metric, values in table_data.rows.items():
        shown = values[offset:] if offset else values
        table.add_row(metric, *[v if v is not None else "-" for v in shown])

    console.print(table)


# ---------------------------------------------------------------------------
# overview
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def overview(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    json_out: JsonOption = False,
) -> None:
    """Show company overview: ratios, sector, pros/cons."""
    async with ScreenerService() as service:
        ov = await service.overview(symbol)

    if json_out:
        print_json(ov)
        return

    info = Table(title=f"{ov.ref.name} ({ov.ref.symbol})", show_header=False)
    info.add_column("Field")
    info.add_column("Value")
    info.add_row("Sector", ov.sector or "-")
    info.add_row("Industry", ov.industry or "-")
    info.add_row("BSE Code", ov.bse_code or "-")
    info.add_row("NSE Code", ov.nse_code or "-")
    info.add_row("Website", ov.website or "-")
    if ov.about:
        info.add_row("About", ov.about)
    console.print(info)

    ratios = ov.ratios
    rtable = Table(title="Key ratios")
    rtable.add_column("Metric")
    rtable.add_column("Value", justify="right")
    rtable.add_row("Market Cap", _fmt_num(ratios.market_cap))
    rtable.add_row("Current Price", _fmt_num(ratios.current_price))
    rtable.add_row("52W High", _fmt_num(ratios.high_52w))
    rtable.add_row("52W Low", _fmt_num(ratios.low_52w))
    rtable.add_row("P/E", _fmt_num(ratios.pe))
    rtable.add_row("Book Value", _fmt_num(ratios.book_value))
    rtable.add_row("Dividend Yield", _fmt_num(ratios.dividend_yield))
    rtable.add_row("ROCE", _fmt_num(ratios.roce))
    rtable.add_row("ROE", _fmt_num(ratios.roe))
    rtable.add_row("Face Value", _fmt_num(ratios.face_value))
    for key, value in ratios.extras.items():
        rtable.add_row(key, value)
    console.print(rtable)

    if ov.pros:
        pros = Table(title="Pros", show_header=False)
        pros.add_column("Pros")
        for p in ov.pros:
            pros.add_row(p)
        console.print(pros)

    if ov.cons:
        cons = Table(title="Cons", show_header=False)
        cons.add_column("Cons")
        for c in ov.cons:
            cons.add_row(c)
        console.print(cons)


# ---------------------------------------------------------------------------
# technical
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def technical(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    days: DaysOption = 365,
    series: Annotated[
        bool, typer.Option("--series", help="Include full indicator series.")
    ] = False,
    json_out: JsonOption = False,
) -> None:
    """Show a technical analysis snapshot (SMA/EMA/RSI/MACD/Bollinger + signals)."""
    async with ScreenerService() as service:
        analysis = await service.technical(symbol, days=days, include_series=series)

    if json_out:
        print_json(analysis)
        return

    snap = analysis.snapshot
    info = Table(title=f"{snap.symbol} technical snapshot as of {snap.as_of}", show_header=False)
    info.add_column("Field")
    info.add_column("Value")
    info.add_row("Close", _fmt_num(snap.close))
    info.add_row("RSI(14)", _fmt_num(snap.rsi14))
    console.print(info)

    sma_table = Table(title="SMA / EMA")
    sma_table.add_column("Period", justify="right")
    sma_table.add_column("SMA", justify="right")
    sma_table.add_column("EMA", justify="right")
    periods = sorted(set(snap.sma) | set(snap.ema))
    for period in periods:
        sma_table.add_row(
            str(period),
            _fmt_num(snap.sma.get(period)),
            _fmt_num(snap.ema.get(period)),
        )
    console.print(sma_table)

    macd_table = Table(title="MACD", show_header=False)
    macd_table.add_column("Field")
    macd_table.add_column("Value")
    for key, value in snap.macd.items():
        macd_table.add_row(key, _fmt_num(value))
    console.print(macd_table)

    boll_table = Table(title="Bollinger Bands", show_header=False)
    boll_table.add_column("Field")
    boll_table.add_column("Value")
    for key, value in snap.bollinger.items():
        boll_table.add_row(key, _fmt_num(value))
    console.print(boll_table)

    sig_table = Table(title="Signals", show_header=False)
    sig_table.add_column("Indicator")
    sig_table.add_column("Signal")
    for key, value in snap.signals.items():
        sig_table.add_row(key, value)
    console.print(sig_table)

    if series and analysis.series:
        console.print(
            f"[dim]Series data included for: {', '.join(analysis.series.keys())} "
            f"(use --json to view full series)[/dim]"
        )


# ---------------------------------------------------------------------------
# events / news (documents)
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def events(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    json_out: JsonOption = False,
) -> None:
    """Show corporate documents: announcements, annual reports, credit ratings, concalls."""
    async with ScreenerService() as service:
        docs = await service.documents(symbol)

    if json_out:
        print_json(docs)
        return

    summary = Table(title=f"{docs.symbol} documents summary", show_header=False)
    summary.add_column("Kind")
    summary.add_column("Count", justify="right")
    summary.add_row("Announcements", str(len(docs.announcements)))
    summary.add_row("Annual Reports", str(len(docs.annual_reports)))
    summary.add_row("Credit Ratings", str(len(docs.credit_ratings)))
    summary.add_row("Concalls", str(len(docs.concalls)))
    console.print(summary)

    _print_doc_list("Announcements", docs.announcements)
    _print_doc_list("Annual Reports", docs.annual_reports)
    _print_doc_list("Credit Ratings", docs.credit_ratings)
    _print_doc_list("Concalls", docs.concalls)


def _print_doc_list(title: str, docs: list[Any]) -> None:
    if not docs:
        return
    table = Table(title=title)
    table.add_column("Date")
    table.add_column("Title")
    table.add_column("Kind")
    table.add_column("URL")
    for d in docs:
        table.add_row(d.date or "-", d.title, d.kind, d.url)
    console.print(table)


@app.command()
@run_async
@handle_errors
async def news(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    json_out: JsonOption = False,
) -> None:
    """Show news-style documents: announcements, credit ratings, and concalls."""
    async with ScreenerService() as service:
        docs = await service.documents(symbol)

    if json_out:
        payload = {
            "symbol": docs.symbol,
            "announcements": [d.model_dump(mode="json") for d in docs.announcements],
            "credit_ratings": [d.model_dump(mode="json") for d in docs.credit_ratings],
            "concalls": [d.model_dump(mode="json") for d in docs.concalls],
        }
        console.print_json(json.dumps(payload, default=str))
        return

    _print_doc_list("Announcements", docs.announcements)
    _print_doc_list("Credit Ratings", docs.credit_ratings)
    _print_doc_list("Concalls", docs.concalls)


# ---------------------------------------------------------------------------
# peers
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def peers(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    json_out: JsonOption = False,
) -> None:
    """Show peer comparison table."""
    async with ScreenerService() as service:
        comparison = await service.peers(symbol)

    if json_out:
        print_json(comparison)
        return

    table = Table(title=f"{comparison.symbol} peers")
    table.add_column("Name")
    table.add_column("Symbol")
    table.add_column("CMP", justify="right")
    table.add_column("P/E", justify="right")
    table.add_column("Mar Cap", justify="right")
    table.add_column("Div Yld", justify="right")
    table.add_column("NP Qtr", justify="right")
    table.add_column("Qtr Profit Var", justify="right")
    table.add_column("Sales Qtr", justify="right")
    table.add_column("Qtr Sales Var", justify="right")
    table.add_column("ROCE", justify="right")

    for row in comparison.peers:
        _add_peer_row(table, row)
    if comparison.median:
        table.add_section()
        _add_peer_row(table, comparison.median)

    console.print(table)


def _add_peer_row(table: Table, row: Any) -> None:
    table.add_row(
        row.name,
        row.symbol or "-",
        _fmt_num(row.cmp),
        _fmt_num(row.pe),
        _fmt_num(row.market_cap),
        _fmt_num(row.div_yield),
        _fmt_num(row.np_qtr),
        _fmt_num(row.qtr_profit_var),
        _fmt_num(row.sales_qtr),
        _fmt_num(row.qtr_sales_var),
        _fmt_num(row.roce),
    )


# ---------------------------------------------------------------------------
# shareholding
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def shareholding(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    json_out: JsonOption = False,
) -> None:
    """Show shareholding pattern (quarterly + yearly)."""
    async with ScreenerService() as service:
        pattern = await service.shareholding(symbol)

    if json_out:
        print_json(pattern)
        return

    if pattern.quarterly:
        print_financial_table(pattern.quarterly, title=f"{symbol} shareholding (quarterly)")
    if pattern.yearly:
        print_financial_table(pattern.yearly, title=f"{symbol} shareholding (yearly)")
    if not pattern.quarterly and not pattern.yearly:
        console.print("[yellow]No shareholding data available.[/yellow]")


# ---------------------------------------------------------------------------
# snapshot
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def snapshot(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    days: DaysOption = 365,
    json_out: JsonOption = False,
) -> None:
    """Show a full snapshot: overview, financials, shareholding, peers, docs, technical."""
    async with ScreenerService() as service:
        full = await service.snapshot(symbol, days=days)

    if json_out:
        print_json(full)
        return

    ov = full.overview
    info = Table(title=f"{ov.ref.name} ({ov.ref.symbol}) snapshot", show_header=False)
    info.add_column("Field")
    info.add_column("Value")
    info.add_row("Sector", ov.sector or "-")
    info.add_row("Industry", ov.industry or "-")
    info.add_row("Market Cap", _fmt_num(ov.ratios.market_cap))
    info.add_row("Current Price", _fmt_num(ov.ratios.current_price))
    info.add_row("P/E", _fmt_num(ov.ratios.pe))
    info.add_row("ROE", _fmt_num(ov.ratios.roe))
    info.add_row("ROCE", _fmt_num(ov.ratios.roce))
    console.print(info)

    if full.technical:
        sig_table = Table(title="Technical signals", show_header=False)
        sig_table.add_column("Indicator")
        sig_table.add_column("Signal")
        for key, value in full.technical.signals.items():
            sig_table.add_row(key, value)
        console.print(sig_table)

    for table_data, label in (
        (full.quarters, "Quarters"),
        (full.profit_loss, "Profit & Loss"),
        (full.balance_sheet, "Balance Sheet"),
        (full.cash_flow, "Cash Flow"),
        (full.ratios, "Ratios"),
    ):
        if table_data:
            print_financial_table(table_data, title=f"{ov.ref.symbol} - {label}")

    if full.shareholding and full.shareholding.quarterly:
        print_financial_table(
            full.shareholding.quarterly, title=f"{ov.ref.symbol} - Shareholding (quarterly)"
        )

    if full.peers:
        peers_table = Table(title=f"{ov.ref.symbol} peers")
        peers_table.add_column("Name")
        peers_table.add_column("CMP", justify="right")
        peers_table.add_column("P/E", justify="right")
        peers_table.add_column("ROCE", justify="right")
        for row in full.peers.peers:
            peers_table.add_row(row.name, _fmt_num(row.cmp), _fmt_num(row.pe), _fmt_num(row.roce))
        console.print(peers_table)

    if full.documents:
        summary = Table(title=f"{ov.ref.symbol} documents summary", show_header=False)
        summary.add_column("Kind")
        summary.add_column("Count", justify="right")
        summary.add_row("Announcements", str(len(full.documents.announcements)))
        summary.add_row("Annual Reports", str(len(full.documents.annual_reports)))
        summary.add_row("Credit Ratings", str(len(full.documents.credit_ratings)))
        summary.add_row("Concalls", str(len(full.documents.concalls)))
        console.print(summary)


# ---------------------------------------------------------------------------
# bulk
# ---------------------------------------------------------------------------

VALID_DATASETS = ["price", "overview", "technical", "financials", "snapshot"]


@app.command()
@run_async
@handle_errors
async def bulk(
    symbols: Annotated[
        list[str], typer.Argument(help="NSE/BSE symbols, e.g. RELIANCE TCS INFY.")
    ],
    dataset: Annotated[
        str,
        typer.Option("--dataset", help="One of: " + ", ".join(VALID_DATASETS)),
    ] = "price",
    days: DaysOption = 365,
    concurrency: Annotated[
        int, typer.Option("--concurrency", help="Max concurrent requests.")
    ] = 8,
    out: Annotated[
        Optional[Path],
        typer.Option("--out", help="Write results to this JSON file via export_data."),
    ] = None,
    json_out: JsonOption = False,
) -> None:
    """Fetch a dataset for multiple symbols concurrently."""
    from screener_ai.bulk import bulk_fetch

    async with ScreenerService() as service:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as progress:
            task_id = progress.add_task(f"Fetching {dataset} for {len(symbols)} symbols", total=len(symbols))

            def on_progress(symbol: str, ok: bool) -> None:
                progress.advance(task_id)
                status = "ok" if ok else "error"
                progress.console.print(f"  {symbol}: {status}")

            results = await bulk_fetch(
                service,
                symbols,
                dataset=dataset,
                days=days,
                concurrency=concurrency,
                on_progress=on_progress,
            )

    if out:
        path = export_data(results, out, fmt="json")
        console.print(f"[bold green]Wrote results to {path}[/bold green]")
        return

    if json_out:
        payload = {
            symbol: (_dump(value) if not isinstance(value, dict) else value)
            for symbol, value in results.items()
        }
        console.print_json(json.dumps(payload, default=str))
        return

    table = Table(title=f"Bulk {dataset} results")
    table.add_column("Symbol")
    table.add_column("Status")
    for symbol, value in results.items():
        if isinstance(value, dict) and "error" in value:
            table.add_row(symbol, f"[red]error: {value['error']}[/red]")
        else:
            table.add_row(symbol, "[green]ok[/green]")
    console.print(table)


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


@app.command()
@run_async
@handle_errors
async def export(
    symbol: Annotated[str, typer.Argument(help="NSE/BSE symbol, e.g. RELIANCE, TCS.")],
    what: Annotated[
        str,
        typer.Option("--what", help="One of: price, fundamentals, snapshot."),
    ] = "snapshot",
    fmt: Annotated[
        str, typer.Option("--fmt", help="One of: json, csv, parquet.")
    ] = "json",
    days: DaysOption = 365,
    statement: Annotated[
        str,
        typer.Option(
            "--statement",
            help="Statement for --what fundamentals. One of: " + ", ".join(VALID_STATEMENTS),
        ),
    ] = "profit-loss",
    out: Annotated[
        Optional[Path],
        typer.Option("--out", help="Output file path (default: <symbol>_<what>.<fmt>)."),
    ] = None,
) -> None:
    """Export company data to a file (JSON/CSV/parquet)."""
    async with ScreenerService() as service:
        if what == "price":
            data: Any = await service.price_history(symbol, days=days)
        elif what == "fundamentals":
            data = await service.financials(symbol, statement=statement)
        elif what == "snapshot":
            data = await service.snapshot(symbol, days=days)
        else:
            err_console.print(
                f"[bold red]Invalid --what {what!r}.[/bold red] "
                "Expected one of: price, fundamentals, snapshot."
            )
            raise typer.Exit(1)

    if out is None:
        out = Path(f"{symbol}_{what}.{fmt}")

    path = export_data(data, out, fmt=fmt)
    console.print(f"[bold green]Wrote {what} for {symbol} to {path}[/bold green]")


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------


@app.command()
@handle_errors
def serve(
    transport: Annotated[
        str,
        typer.Option("--transport", help="Transport: stdio or http."),
    ] = "stdio",
    host: Annotated[str, typer.Option("--host", help="HTTP host to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="HTTP port to bind.")] = 8631,
) -> None:
    """Run the screener MCP server (stdio or streamable-http transport)."""
    from screener_ai import mcp_server

    if transport == "stdio":
        mcp_server.run_stdio()
    elif transport == "http":
        mcp_server.run_http(host=host, port=port)
    else:
        err_console.print(
            f"[bold red]Invalid --transport {transport!r}.[/bold red] "
            "Expected 'stdio' or 'http'."
        )
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
