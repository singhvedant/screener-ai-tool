"""Pydantic v2 data models shared across the screener_ai package."""

from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, Field

_NUMERIC_CLEAN_RE = re.compile(r"[,\s%₹]")


class SearchResult(BaseModel):
    """A single result from the company search API."""

    id: int
    name: str
    url: str
    symbol: str | None = None

    def model_post_init(self, __context: object) -> None:
        if self.symbol is None:
            self.symbol = _symbol_from_url(self.url)


def _symbol_from_url(url: str) -> str | None:
    """Extract the company symbol from a screener.in company URL.

    e.g. ``/company/RELIANCE/consolidated/`` -> ``RELIANCE``
         ``/company/TATAELXSI/`` -> ``TATAELXSI``
    """
    parts = [p for p in url.split("/") if p]
    try:
        idx = parts.index("company")
    except ValueError:
        return None
    if idx + 1 >= len(parts):
        return None
    return parts[idx + 1]


class CompanyRef(BaseModel):
    """Reference identifiers for a company."""

    symbol: str
    name: str
    company_id: int
    warehouse_id: int | None = None
    consolidated: bool


class PricePoint(BaseModel):
    """A single day's price/volume/indicator data point."""

    date: dt.date
    close: float
    dma50: float | None = None
    dma200: float | None = None
    volume: int | None = None
    delivery_pct: float | None = None


class PriceHistory(BaseModel):
    """A series of price points for a symbol."""

    symbol: str
    days: int
    points: list[PricePoint] = Field(default_factory=list)


class KeyRatios(BaseModel):
    """Key valuation/financial ratios shown at the top of a company page."""

    market_cap: float | None = None
    current_price: float | None = None
    high_52w: float | None = None
    low_52w: float | None = None
    pe: float | None = None
    book_value: float | None = None
    dividend_yield: float | None = None
    roce: float | None = None
    roe: float | None = None
    face_value: float | None = None
    extras: dict[str, str] = Field(default_factory=dict)


class CompanyOverview(BaseModel):
    """High-level overview of a company."""

    ref: CompanyRef
    about: str | None = None
    website: str | None = None
    bse_code: str | None = None
    nse_code: str | None = None
    sector: str | None = None
    industry: str | None = None
    ratios: KeyRatios
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)


class FinancialTable(BaseModel):
    """A financial statement table (e.g. profit & loss, balance sheet)."""

    kind: Literal["quarters", "profit-loss", "balance-sheet", "cash-flow", "ratios"]
    columns: list[str] = Field(default_factory=list)
    rows: dict[str, list[str | None]] = Field(default_factory=dict)

    def numeric(self) -> dict[str, list[float | None]]:
        """Return :attr:`rows` with each cell converted to ``float`` (or ``None``).

        Strips thousands separators (``,``), percent signs (``%``) and the
        rupee symbol (``₹``) before conversion. Empty/placeholder values
        (``""``, ``"--"``, ``None``) become ``None``.
        """
        return {key: [_to_float(v) for v in values] for key, values in self.rows.items()}


def _to_float(value: str | None) -> float | None:
    """Convert a raw screener.in numeric string to ``float`` or ``None``."""
    if value is None:
        return None
    cleaned = _NUMERIC_CLEAN_RE.sub("", value).strip()
    if cleaned in ("", "-", "--"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


class ShareholdingPattern(BaseModel):
    """Quarterly and yearly shareholding pattern tables."""

    quarterly: FinancialTable | None = None
    yearly: FinancialTable | None = None


class PeerRow(BaseModel):
    """A single row in the peer comparison table."""

    name: str
    symbol: str | None = None
    cmp: float | None = None
    pe: float | None = None
    market_cap: float | None = None
    div_yield: float | None = None
    np_qtr: float | None = None
    qtr_profit_var: float | None = None
    sales_qtr: float | None = None
    qtr_sales_var: float | None = None
    roce: float | None = None


class PeerComparison(BaseModel):
    """Peer comparison table for a company."""

    symbol: str
    peers: list[PeerRow] = Field(default_factory=list)
    median: PeerRow | None = None


class DocumentLink(BaseModel):
    """A link to an announcement, report, rating, or concall artifact."""

    title: str
    url: str
    date: str | None = None
    kind: Literal[
        "announcement",
        "annual_report",
        "credit_rating",
        "concall_transcript",
        "concall_notes",
        "concall_ppt",
        "other",
    ]


class CorporateDocs(BaseModel):
    """Corporate documents and announcements for a company."""

    symbol: str
    announcements: list[DocumentLink] = Field(default_factory=list)
    annual_reports: list[DocumentLink] = Field(default_factory=list)
    credit_ratings: list[DocumentLink] = Field(default_factory=list)
    concalls: list[DocumentLink] = Field(default_factory=list)


class IndicatorSeries(BaseModel):
    """A single technical indicator series, aligned to ``dates``."""

    name: str
    params: dict = Field(default_factory=dict)
    dates: list[dt.date] = Field(default_factory=list)
    values: list[float | None] = Field(default_factory=list)


class MACDResult(BaseModel):
    """MACD indicator result: macd line, signal line, and histogram."""

    macd: IndicatorSeries
    signal: IndicatorSeries
    histogram: IndicatorSeries


class BollingerResult(BaseModel):
    """Bollinger Bands result: upper, middle, and lower bands."""

    upper: IndicatorSeries
    middle: IndicatorSeries
    lower: IndicatorSeries


class TechnicalSnapshot(BaseModel):
    """Latest technical indicator values and simple signals for a symbol."""

    symbol: str
    as_of: dt.date
    close: float
    sma: dict[int, float | None] = Field(default_factory=dict)
    ema: dict[int, float | None] = Field(default_factory=dict)
    rsi14: float | None = None
    macd: dict[str, float | None] = Field(default_factory=dict)
    bollinger: dict[str, float | None] = Field(default_factory=dict)
    signals: dict[str, str] = Field(default_factory=dict)


class TechnicalAnalysis(BaseModel):
    """Full technical analysis result for a symbol."""

    symbol: str
    days: int
    snapshot: TechnicalSnapshot
    series: dict[str, IndicatorSeries] | None = None


class FullSnapshot(BaseModel):
    """Aggregated snapshot of everything known about a company."""

    overview: CompanyOverview
    quarters: FinancialTable | None = None
    profit_loss: FinancialTable | None = None
    balance_sheet: FinancialTable | None = None
    cash_flow: FinancialTable | None = None
    ratios: FinancialTable | None = None
    shareholding: ShareholdingPattern | None = None
    peers: PeerComparison | None = None
    documents: CorporateDocs | None = None
    technical: TechnicalSnapshot | None = None
