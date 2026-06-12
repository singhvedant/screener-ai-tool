"""Async HTTP client for screener.in."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from . import auth
from .auth import SessionStore
from .exceptions import (
    AuthenticationError,
    NotFoundError,
    ParseError,
    RateLimitError,
    ScreenerError,
)
from .models import SearchResult

logger = logging.getLogger("screener_ai.client")

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.screener.in/",
}

JSON_HEADERS = {
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}


class RateLimiter:
    """Simple async token-bucket rate limiter."""

    def __init__(self, rate: float = 2.0, burst: int = 5) -> None:
        if rate <= 0:
            raise ValueError("rate must be positive")
        if burst <= 0:
            raise ValueError("burst must be positive")
        self.rate = rate
        self.burst = burst
        self._tokens = float(burst)
        self._updated = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Block until a token is available, then consume it."""
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = now - self._updated
                self._updated = now
                self._tokens = min(self.burst, self._tokens + elapsed * self.rate)
                if self._tokens >= 1:
                    self._tokens -= 1
                    return
                deficit = 1 - self._tokens
                wait_time = deficit / self.rate
            await asyncio.sleep(wait_time)


class ScreenerClient:
    """Async HTTP client for screener.in with rate limiting, retries, and session persistence."""

    BASE = "https://www.screener.in"

    def __init__(
        self,
        state_dir: Path | None = None,
        rate: float = 2.0,
        burst: int = 5,
        max_retries: int = 3,
        timeout: float = 20.0,
    ) -> None:
        self._session_store = SessionStore(state_dir)
        self._rate_limiter = RateLimiter(rate=rate, burst=burst)
        self.max_retries = max_retries

        limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
        self._http = httpx.AsyncClient(
            base_url=self.BASE,
            headers=DEFAULT_HEADERS,
            limits=limits,
            timeout=timeout,
            follow_redirects=False,
        )

        cookies = self._session_store.load()
        if cookies:
            for name, value in cookies.items():
                self._http.cookies.set(name, value, domain="www.screener.in")

    async def __aenter__(self) -> ScreenerClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    @property
    def is_authenticated(self) -> bool:
        """``True`` if the cookie jar contains a ``sessionid`` cookie."""
        return "sessionid" in self._http.cookies

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        follow_redirects: bool = False,
    ) -> httpx.Response:
        """Issue an HTTP request with rate limiting and retry/backoff handling."""
        url = path if path.startswith("http") else urljoin(self.BASE + "/", path.lstrip("/"))

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            await self._rate_limiter.acquire()
            try:
                response = await self._http.request(
                    method,
                    url,
                    params=params,
                    data=data,
                    headers=headers,
                    follow_redirects=follow_redirects,
                )
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    raise ScreenerError(
                        f"Transport error requesting {url}: {exc}"
                    ) from exc
                await self._sleep_backoff(attempt)
                continue

            if response.status_code == 404:
                raise NotFoundError(f"Resource not found: {url}")

            if response.status_code == 429:
                if attempt >= self.max_retries:
                    retry_after = _parse_retry_after(response)
                    raise RateLimitError(
                        f"Rate limited by screener.in: {url}", retry_after=retry_after
                    )
                retry_after = _parse_retry_after(response)
                delay = retry_after if retry_after is not None else _backoff_delay(attempt, base=2.0)
                logger.warning(
                    "Rate limited (429) on %s, retrying in %.2fs (attempt %d/%d)",
                    url,
                    delay,
                    attempt + 1,
                    self.max_retries,
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code >= 500:
                if attempt >= self.max_retries:
                    response.raise_for_status()
                logger.warning(
                    "Server error %d on %s, retrying (attempt %d/%d)",
                    response.status_code,
                    url,
                    attempt + 1,
                    self.max_retries,
                )
                await self._sleep_backoff(attempt)
                continue

            if response.status_code in (401, 403):
                raise AuthenticationError(
                    f"Authentication required or session expired for {url} "
                    f"(status {response.status_code})"
                )

            response.raise_for_status()
            return response

        # Should be unreachable, but keep mypy/type-checkers happy.
        if last_exc is not None:
            raise ScreenerError(f"Request to {url} failed: {last_exc}") from last_exc
        raise ScreenerError(f"Request to {url} failed after {self.max_retries} retries")

    async def _sleep_backoff(self, attempt: int) -> None:
        delay = _backoff_delay(attempt)
        await asyncio.sleep(delay)

    async def get_html(self, path: str, params: dict[str, Any] | None = None) -> str:
        """Fetch ``path`` and return the response body as text (HTML)."""
        response = await self._request(
            "GET", path, params=params, follow_redirects=True
        )
        return response.text

    async def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """Fetch ``path`` and parse the response body as JSON."""
        response = await self._request(
            "GET", path, params=params, headers=JSON_HEADERS, follow_redirects=True
        )
        try:
            return response.json()
        except ValueError as exc:
            raise ParseError(f"Failed to parse JSON from {path}: {exc}") from exc

    async def search(self, query: str) -> list[SearchResult]:
        """Search for companies by name/symbol."""
        payload = await self.get_json("/api/company/search/", params={"q": query})
        if not isinstance(payload, list):
            raise ParseError(f"Unexpected search response for query {query!r}")
        return [SearchResult(**item) for item in payload]

    async def company_html(self, symbol: str, consolidated: bool = True) -> str:
        """Fetch the company page HTML, falling back to the standalone page on 404."""
        symbol = symbol.upper()
        if consolidated:
            try:
                return await self.get_html(f"/company/{symbol}/consolidated/")
            except NotFoundError:
                logger.info(
                    "Consolidated page for %s not found, falling back to standalone",
                    symbol,
                )
                return await self.get_html(f"/company/{symbol}/")
        return await self.get_html(f"/company/{symbol}/")

    async def chart(
        self,
        company_id: int,
        metrics: str = "Price-DMA50-DMA200-Volume",
        days: int = 365,
    ) -> dict:
        """Fetch chart data for ``company_id``."""
        payload = await self.get_json(
            f"/api/company/{company_id}/chart/",
            params={"q": metrics, "days": days},
        )
        if not isinstance(payload, dict):
            raise ParseError(f"Unexpected chart response for company {company_id}")
        return payload

    async def peers_html(self, warehouse_id: int) -> str:
        """Fetch the peers comparison HTML fragment for ``warehouse_id``."""
        return await self.get_html(f"/api/company/{warehouse_id}/peers/")

    async def login(self, email: str, password: str) -> bool:
        """Log in to screener.in, persisting cookies on success."""
        return await auth.login(self, email, password)

    def logout(self) -> None:
        """Clear the in-memory cookie jar and remove the persisted session."""
        self._http.cookies.clear()
        self._session_store.clear()


def _backoff_delay(attempt: int, base: float = 0.5, cap: float = 30.0) -> float:
    """Compute an exponential backoff delay with jitter for ``attempt`` (0-indexed)."""
    exp = min(cap, base * (2**attempt))
    # equal jitter: always wait at least half the exponential window, so 429
    # retries back off meaningfully instead of re-hitting within milliseconds
    return exp / 2 + random.uniform(0, exp / 2)


def _parse_retry_after(response: httpx.Response) -> float | None:
    """Parse the ``Retry-After`` header (seconds or HTTP-date) into seconds."""
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        try:
            from email.utils import parsedate_to_datetime

            dt_value = parsedate_to_datetime(value)
            if dt_value is None:
                return None
            delta = dt_value.timestamp() - time.time()
            return max(0.0, delta)
        except (TypeError, ValueError):
            return None
