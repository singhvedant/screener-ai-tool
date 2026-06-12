"""Exception hierarchy for the screener_ai package."""

from __future__ import annotations


class ScreenerError(Exception):
    """Base class for all screener_ai errors."""


class AuthenticationError(ScreenerError):
    """Raised when login fails or the session has expired."""


class RateLimitError(ScreenerError):
    """Raised when screener.in rate-limits us (HTTP 429) and retries are exhausted."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class NotFoundError(ScreenerError):
    """Raised when a requested resource (e.g. company symbol) does not exist."""


class ParseError(ScreenerError):
    """Raised when HTML/JSON content from screener.in cannot be parsed as expected."""
