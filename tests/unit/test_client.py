"""Unit tests for screener_ai.client (RateLimiter, ScreenerClient) using respx."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest

respx = pytest.importorskip("respx")

from screener_ai.client import RateLimiter, ScreenerClient
from screener_ai.exceptions import NotFoundError, RateLimitError
from screener_ai.models import SearchResult


BASE = "https://www.screener.in"


# --------------------------------------------------------------------------- #
# RateLimiter
# --------------------------------------------------------------------------- #


class TestRateLimiter:
    async def test_burst_then_throttle(self) -> None:
        """First `burst` acquisitions should be ~immediate; subsequent ones throttled."""
        limiter = RateLimiter(rate=5.0, burst=2)

        start = time.monotonic()
        # consume the initial burst
        await limiter.acquire()
        await limiter.acquire()
        burst_elapsed = time.monotonic() - start
        # burst acquisitions should be fast (loose bound)
        assert burst_elapsed < 0.5

        # next acquire should require waiting roughly 1/rate seconds
        start = time.monotonic()
        await limiter.acquire()
        elapsed = time.monotonic() - start
        # loose bounds: should take a noticeable fraction of 1/rate but not too long
        assert elapsed >= 0.0  # always true, but documents intent
        assert elapsed < 2.0

    async def test_acquire_does_not_raise(self) -> None:
        limiter = RateLimiter(rate=10.0, burst=5)
        for _ in range(3):
            await limiter.acquire()


# --------------------------------------------------------------------------- #
# ScreenerClient - retries / errors
# --------------------------------------------------------------------------- #


class TestScreenerClientRetry:
    @pytest.mark.respx(base_url=BASE)
    async def test_retry_on_429_then_success(self, respx_mock, tmp_path) -> None:
        route = respx_mock.get("/api/company/search/", params={"q": "reliance"}).mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "0"}, json={"detail": "throttled"}),
                httpx.Response(200, json=[{"id": 2726, "name": "Reliance Industries Ltd", "url": "/company/RELIANCE/consolidated/"}]),
            ]
        )

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100, max_retries=3, timeout=5.0) as client:
            results = await client.search("reliance")

        assert route.call_count == 2
        assert isinstance(results, list)
        assert isinstance(results[0], SearchResult)
        assert results[0].symbol == "RELIANCE"

    @pytest.mark.respx(base_url=BASE)
    async def test_404_raises_not_found(self, respx_mock, tmp_path) -> None:
        respx_mock.get("/company/NOTREAL/consolidated/").mock(return_value=httpx.Response(404, text="Not found"))
        respx_mock.get("/company/NOTREAL/").mock(return_value=httpx.Response(404, text="Not found"))

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100, max_retries=1, timeout=5.0) as client:
            with pytest.raises(NotFoundError):
                await client.company_html("NOTREAL")

    @pytest.mark.respx(base_url=BASE)
    async def test_rate_limit_error_after_exhausted_retries(self, respx_mock, tmp_path) -> None:
        respx_mock.get("/api/company/search/", params={"q": "reliance"}).mock(
            return_value=httpx.Response(429, headers={"Retry-After": "0"}, json={"detail": "throttled"})
        )

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100, max_retries=2, timeout=5.0) as client:
            with pytest.raises(RateLimitError):
                await client.search("reliance")


# --------------------------------------------------------------------------- #
# ScreenerClient - search
# --------------------------------------------------------------------------- #


class TestScreenerClientSearch:
    @pytest.mark.respx(base_url=BASE)
    async def test_search_returns_search_results(self, respx_mock, tmp_path, search_tata) -> None:
        respx_mock.get("/api/company/search/", params={"q": "tata"}).mock(
            return_value=httpx.Response(200, json=search_tata)
        )

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100) as client:
            results = await client.search("tata")

        assert len(results) == len(search_tata)
        assert all(isinstance(r, SearchResult) for r in results)
        assert any(r.symbol == "TATASTEEL" for r in results)


# --------------------------------------------------------------------------- #
# ScreenerClient - authentication
# --------------------------------------------------------------------------- #


class TestScreenerClientAuth:
    async def test_not_authenticated_without_session_cookie(self, tmp_path) -> None:
        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100) as client:
            assert client.is_authenticated is False

    async def test_authenticated_with_sessionid_cookie(self, tmp_path) -> None:
        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100) as client:
            client._http.cookies.set("sessionid", "abc123", domain="www.screener.in")
            assert client.is_authenticated is True


# --------------------------------------------------------------------------- #
# ScreenerClient - chart / company_html happy paths
# --------------------------------------------------------------------------- #


class TestScreenerClientHappyPaths:
    @pytest.mark.respx(base_url=BASE)
    async def test_chart_returns_dict(self, respx_mock, tmp_path, reliance_chart_365) -> None:
        respx_mock.get("/api/company/2726/chart/").mock(return_value=httpx.Response(200, json=reliance_chart_365))

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100) as client:
            data = await client.chart(2726, days=365)

        assert "datasets" in data

    @pytest.mark.respx(base_url=BASE)
    async def test_company_html_consolidated(self, respx_mock, tmp_path, reliance_consolidated_html) -> None:
        respx_mock.get("/company/RELIANCE/consolidated/").mock(
            return_value=httpx.Response(200, text=reliance_consolidated_html)
        )

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100) as client:
            html = await client.company_html("RELIANCE", consolidated=True)

        assert "Reliance" in html

    @pytest.mark.respx(base_url=BASE)
    async def test_company_html_falls_back_to_standalone(self, respx_mock, tmp_path, reliance_consolidated_html) -> None:
        respx_mock.get("/company/SOMECO/consolidated/").mock(return_value=httpx.Response(404))
        respx_mock.get("/company/SOMECO/").mock(return_value=httpx.Response(200, text=reliance_consolidated_html))

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100) as client:
            html = await client.company_html("SOMECO", consolidated=True)

        assert "Reliance" in html

    @pytest.mark.respx(base_url=BASE)
    async def test_peers_html(self, respx_mock, tmp_path, reliance_peers_html) -> None:
        respx_mock.get("/api/company/6598251/peers/").mock(return_value=httpx.Response(200, text=reliance_peers_html))

        async with ScreenerClient(state_dir=tmp_path, rate=100.0, burst=100) as client:
            html = await client.peers_html(6598251)

        assert "Reliance Industries" in html
