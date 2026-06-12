"""Live integration tests against the real screener.in service.

These tests hit the network and are skipped by default. Run with:

    pytest -m integration

Any network/availability error causes a graceful ``pytest.skip`` rather than
a failure, since screener.in may rate-limit or be unreachable in CI.
"""

from __future__ import annotations

import httpx
import pytest

from screener_ai.exceptions import RateLimitError, ScreenerError
from screener_ai.service import ScreenerService

pytestmark = pytest.mark.integration


@pytest.fixture
async def service():
    async with ScreenerService() as svc:
        yield svc


async def test_live_search_reliance(service: ScreenerService) -> None:
    try:
        results = await service.search("reliance")
    except (httpx.HTTPError, ScreenerError) as exc:
        pytest.skip(f"network error during search: {exc}")

    if not results:
        pytest.skip("no search results returned (possibly rate-limited)")

    assert any("Reliance" in r.name for r in results)
    assert any(r.symbol == "RELIANCE" for r in results)


async def test_live_price_history_reliance(service: ScreenerService) -> None:
    try:
        history = await service.price_history("RELIANCE", days=30)
    except RateLimitError as exc:
        pytest.skip(f"rate limited: {exc}")
    except (httpx.HTTPError, ScreenerError) as exc:
        pytest.skip(f"network error during price_history: {exc}")

    if not history.points:
        pytest.skip("no price points returned (possibly rate-limited)")

    assert history.symbol == "RELIANCE"
    assert history.days == 30
    assert all(p.close > 0 for p in history.points)


async def test_live_overview_reliance(service: ScreenerService) -> None:
    try:
        overview = await service.overview("RELIANCE")
    except RateLimitError as exc:
        pytest.skip(f"rate limited: {exc}")
    except (httpx.HTTPError, ScreenerError) as exc:
        pytest.skip(f"network error during overview: {exc}")

    assert "Reliance" in overview.ref.name
    assert overview.ref.symbol == "RELIANCE"
    assert overview.ratios is not None
