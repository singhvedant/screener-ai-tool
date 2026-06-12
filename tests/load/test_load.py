"""Load test: bulk_fetch over 500+ symbols (real NIFTY100-ish + synthetic fakes).

Run with:

    pytest -m load

This test hits the live screener.in service. It is deliberately heavy and is
excluded from the default test run (see ``pyproject.toml`` markers).
"""

from __future__ import annotations

import time

import pytest

from screener_ai.bulk import bulk_fetch
from screener_ai.service import ScreenerService

pytestmark = pytest.mark.load

try:
    import pytest_timeout  # noqa: F401

    HAS_TIMEOUT = True
except ImportError:
    HAS_TIMEOUT = False


# A representative slice of large/liquid NSE symbols (NIFTY100-ish), real tickers.
NIFTY100_ISH = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "HINDUNILVR", "ITC", "SBIN",
    "BHARTIARTL", "BAJFINANCE", "KOTAKBANK", "LT", "AXISBANK", "ASIANPAINT", "MARUTI",
    "TITAN", "SUNPHARMA", "ULTRACEMCO", "WIPRO", "NESTLEIND", "ONGC", "NTPC", "POWERGRID",
    "M&M", "TATAMOTORS", "TATASTEEL", "JSWSTEEL", "ADANIENT", "ADANIPORTS", "COALINDIA",
    "HCLTECH", "TECHM", "BAJAJFINSV", "DRREDDY", "CIPLA", "DIVISLAB", "GRASIM",
    "BRITANNIA", "EICHERMOT", "HEROMOTOCO", "BAJAJ-AUTO", "HINDALCO", "TATACONSUM",
    "APOLLOHOSP", "SBILIFE", "HDFCLIFE", "BPCL", "IOC", "UPL", "SHREECEM", "INDUSINDBK",
    "PIDILITIND", "DABUR", "GODREJCP", "HAVELLS", "DLF", "SIEMENS", "AMBUJACEM",
    "BANKBARODA", "PNB", "CANBK", "GAIL", "VEDL", "ZOMATO", "TRENT", "LTIM", "BEL",
    "CHOLAFIN", "PFC", "RECLTD", "TVSMOTOR", "BOSCHLTD", "MOTHERSON", "MARICO",
    "COLPAL", "BERGEPAINT", "PAGEIND", "NAUKRI", "INDIGO", "TORNTPHARM", "LUPIN",
    "AUROPHARMA", "BIOCON", "ICICIPRULI", "ICICIGI", "BANDHANBNK", "FEDERALBNK",
    "IDFCFIRSTB", "AUBANK", "MUTHOOTFIN", "SHRIRAMFIN", "ABB", "CUMMINSIND",
    "HINDPETRO", "PETRONET", "GUJGASLTD", "TATAPOWER", "ADANIGREEN", "ADANIPOWER",
    "JINDALSTEL", "SAIL", "NMDC", "MRF", "BALKRISIND", "ASHOKLEY",
]


def _build_symbol_list(target: int = 500) -> list[str]:
    """Real NIFTY100-ish symbols followed by synthetic 'FAKE{i}' symbols.

    The fakes are guaranteed to error (proving error isolation in
    :func:`bulk_fetch`); padding to ``target`` total symbols.
    """
    symbols = list(NIFTY100_ISH)
    i = 0
    while len(symbols) < target:
        symbols.append(f"FAKE{i}")
        i += 1
    return symbols[:target]


SYMBOLS = _build_symbol_list(500)
REAL_SYMBOLS = NIFTY100_ISH


@pytest.fixture
async def service():
    async with ScreenerService() as svc:
        yield svc


def _maybe_timeout(seconds: int):
    if HAS_TIMEOUT:
        return pytest.mark.timeout(seconds)
    return pytest.mark.skip(reason="pytest-timeout not installed; skipping timeout-bound load test")


@_maybe_timeout(900)
async def test_bulk_fetch_price_500_symbols(service: ScreenerService) -> None:
    progress_calls: list[tuple[str, bool]] = []

    def on_progress(symbol: str, ok: bool) -> None:
        progress_calls.append((symbol, ok))

    start = time.monotonic()
    results = await bulk_fetch(
        service,
        SYMBOLS,
        dataset="price",
        days=30,
        concurrency=16,
        on_progress=on_progress,
    )
    elapsed = time.monotonic() - start

    print(f"\nbulk_fetch(price, days=30) over {len(SYMBOLS)} symbols took {elapsed:.1f}s")

    assert len(results) == len(SYMBOLS)
    assert len(progress_calls) == len(SYMBOLS)

    real_successes = sum(
        1 for sym in REAL_SYMBOLS if sym in results and not (isinstance(results[sym], dict) and "error" in results[sym])
    )
    fake_results = [results[s] for s in SYMBOLS if s.startswith("FAKE")]

    print(f"real symbol successes: {real_successes}/{len(REAL_SYMBOLS)}")
    print(f"fake symbol failures: {sum(1 for r in fake_results if isinstance(r, dict) and 'error' in r)}/{len(fake_results)}")

    # at least 80% of the real symbols should succeed
    assert real_successes >= 0.8 * len(REAL_SYMBOLS)

    # fake symbols are expected to error out, proving per-symbol error isolation
    assert all(isinstance(r, dict) and "error" in r for r in fake_results)


@_maybe_timeout(900)
async def test_bulk_fetch_price_history_5y_first_20_real_symbols(service: ScreenerService) -> None:
    symbols = REAL_SYMBOLS[:20]

    start = time.monotonic()
    results = await bulk_fetch(
        service,
        symbols,
        dataset="price",
        days=1825,  # 5 years
        concurrency=16,
    )
    elapsed = time.monotonic() - start

    print(f"\nbulk_fetch(price, days=1825) over {len(symbols)} real symbols took {elapsed:.1f}s")

    successes = sum(1 for sym in symbols if not (isinstance(results[sym], dict) and "error" in results[sym]))
    print(f"successes: {successes}/{len(symbols)}")

    assert len(results) == len(symbols)
    assert successes >= 0.8 * len(symbols)
