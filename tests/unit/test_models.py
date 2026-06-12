"""Unit tests for screener_ai.models."""

from __future__ import annotations

import datetime as dt

from screener_ai.models import (
    CompanyOverview,
    CompanyRef,
    FinancialTable,
    KeyRatios,
    PeerComparison,
    PeerRow,
    PriceHistory,
    PricePoint,
    SearchResult,
    TechnicalSnapshot,
)


class TestFinancialTableNumeric:
    def test_numeric_strips_commas_and_percent(self) -> None:
        table = FinancialTable(
            kind="profit-loss",
            columns=["Mar 2023", "Mar 2024"],
            rows={
                "Sales": ["1,234.5", "2,345.6"],
                "OPM %": ["12.3%", "15.0%"],
                "Missing": ["", "--"],
                "Nulls": [None, None],
            },
        )
        numeric = table.numeric()
        assert numeric["Sales"] == [1234.5, 2345.6]
        assert numeric["OPM %"] == [12.3, 15.0]
        assert numeric["Missing"] == [None, None]
        assert numeric["Nulls"] == [None, None]

    def test_numeric_handles_rupee_symbol(self) -> None:
        table = FinancialTable(
            kind="ratios",
            columns=["Mar 2024"],
            rows={"Book Value": ["₹ 668"]},
        )
        assert table.numeric()["Book Value"] == [668.0]

    def test_numeric_returns_floats(self) -> None:
        table = FinancialTable(
            kind="quarters",
            columns=["Mar 2024", "Jun 2024"],
            rows={"Sales+": ["294,059", "243,632"]},
        )
        numeric = table.numeric()
        assert all(isinstance(v, float) for v in numeric["Sales+"])


class TestModelRoundTrip:
    def test_search_result_round_trip(self) -> None:
        original = SearchResult(id=2726, name="Reliance Industries Ltd", url="/company/RELIANCE/consolidated/")
        dumped = original.model_dump()
        restored = SearchResult.model_validate(dumped)
        assert restored == original
        assert restored.symbol == "RELIANCE"

    def test_company_ref_round_trip(self) -> None:
        original = CompanyRef(
            symbol="RELIANCE",
            name="Reliance Industries Ltd",
            company_id=2726,
            warehouse_id=6598251,
            consolidated=True,
        )
        dumped = original.model_dump()
        restored = CompanyRef.model_validate(dumped)
        assert restored == original

    def test_price_history_round_trip(self) -> None:
        original = PriceHistory(
            symbol="RELIANCE",
            days=365,
            points=[
                PricePoint(date=dt.date(2026, 6, 11), close=1263.0, dma50=1349.45, dma200=1398.79, volume=14759794, delivery_pct=None),
                PricePoint(date=dt.date(2026, 6, 10), close=1258.8, dma50=1352.97, dma200=1400.16, volume=25076467, delivery_pct=50.0),
            ],
        )
        dumped = original.model_dump(mode="json")
        restored = PriceHistory.model_validate(dumped)
        assert restored == original
        assert restored.points[0].date == dt.date(2026, 6, 11)

    def test_key_ratios_and_overview_round_trip(self) -> None:
        ratios = KeyRatios(
            market_cap=1708618.0,
            current_price=1263.0,
            high_52w=1612.0,
            low_52w=1254.0,
            pe=22.0,
            book_value=668.0,
            dividend_yield=0.48,
            roce=10.3,
            roe=8.91,
            face_value=10.0,
            extras={"Industry PE": "20.5"},
        )
        overview = CompanyOverview(
            ref=CompanyRef(symbol="RELIANCE", name="Reliance Industries Ltd", company_id=2726, warehouse_id=6598251, consolidated=True),
            about="Reliance Industries Limited is engaged in...",
            website="http://www.ril.com",
            bse_code="500325",
            nse_code="RELIANCE",
            sector="Energy",
            industry="Refineries",
            ratios=ratios,
            pros=["Strong fundamentals"],
            cons=["Low ROE"],
        )
        dumped = overview.model_dump(mode="json")
        restored = CompanyOverview.model_validate(dumped)
        assert restored == overview

    def test_financial_table_round_trip(self) -> None:
        table = FinancialTable(
            kind="quarters",
            columns=["Mar 2025", "Jun 2025"],
            rows={"Sales+": ["261,388", "243,632"], "Net Profit": ["22,422", None]},
        )
        dumped = table.model_dump(mode="json")
        restored = FinancialTable.model_validate(dumped)
        assert restored == table
        assert restored.numeric()["Net Profit"] == [22422.0, None]

    def test_peer_comparison_round_trip(self) -> None:
        peer = PeerRow(
            name="Reliance Industries",
            symbol="RELIANCE",
            cmp=1262.60,
            pe=22.01,
            market_cap=1708617.87,
            div_yield=0.48,
            np_qtr=20589.0,
            qtr_profit_var=-12.55,
            sales_qtr=294059.0,
            qtr_sales_var=12.50,
            roce=10.26,
        )
        comparison = PeerComparison(symbol="RELIANCE", peers=[peer], median=peer)
        dumped = comparison.model_dump(mode="json")
        restored = PeerComparison.model_validate(dumped)
        assert restored == comparison

    def test_technical_snapshot_round_trip(self) -> None:
        snapshot = TechnicalSnapshot(
            symbol="RELIANCE",
            as_of=dt.date(2026, 6, 11),
            close=1263.0,
            sma={20: 1280.5, 50: 1349.45},
            ema={12: 1270.1, 26: 1300.2},
            rsi14=55.5,
            macd={"macd": 1.2, "signal": 0.9, "histogram": 0.3},
            bollinger={"upper": 1320.0, "middle": 1280.0, "lower": 1240.0},
            signals={"rsi": "neutral", "macd": "bullish_crossover", "trend": "below_dma200"},
        )
        dumped = snapshot.model_dump(mode="json")
        restored = TechnicalSnapshot.model_validate(dumped)
        assert restored == snapshot
