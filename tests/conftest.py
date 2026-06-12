"""Shared pytest fixtures for the screener_ai test suite.

Loads the captured fixture files from ``tests/fixtures`` (real data pulled
from screener.in, used as ground truth across unit tests).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Path to the tests/fixtures directory."""
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def reliance_consolidated_html() -> str:
    """Raw HTML for Reliance Industries' consolidated company page."""
    return (FIXTURES_DIR / "reliance_consolidated.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def reliance_peers_html() -> str:
    """Raw HTML fragment for the Reliance Industries peer comparison table."""
    return (FIXTURES_DIR / "reliance_peers.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def reliance_chart_365() -> dict:
    """Parsed JSON payload for the Reliance 365-day price chart."""
    return json.loads((FIXTURES_DIR / "reliance_chart_365.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def search_tata() -> list[dict]:
    """Parsed JSON payload for a search of 'tata' on screener.in."""
    return json.loads((FIXTURES_DIR / "search_tata.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def price_history(reliance_chart_365: dict):
    """A ``PriceHistory`` built from the Reliance 365-day chart fixture."""
    from screener_ai.parsers import parse_chart

    return parse_chart(reliance_chart_365, symbol="RELIANCE", days=365)
