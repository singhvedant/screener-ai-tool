"""Unit tests for screener_ai.parsers against captured fixture data."""

from __future__ import annotations

import datetime as dt

import pytest

from screener_ai.parsers import (
    parse_chart,
    parse_company_ref,
    parse_documents,
    parse_financial_table,
    parse_overview,
    parse_peers_table,
    parse_search,
    parse_shareholding,
    to_float,
)


# --------------------------------------------------------------------------- #
# to_float
# --------------------------------------------------------------------------- #


class TestToFloat:
    def test_thousands_separator(self) -> None:
        assert to_float("1,234.5") == 1234.5

    def test_percent_suffix(self) -> None:
        assert to_float("12.3%") == 12.3

    def test_empty_string(self) -> None:
        assert to_float("") is None

    def test_dash_placeholder(self) -> None:
        assert to_float("--") is None

    def test_none_input(self) -> None:
        assert to_float(None) is None

    def test_combined_separators(self) -> None:
        assert to_float("₹ 17,08,618") == 1708618.0

    def test_negative_number(self) -> None:
        assert to_float("-12.55") == -12.55

    def test_plain_integer(self) -> None:
        assert to_float("294059") == 294059.0


# --------------------------------------------------------------------------- #
# parse_search
# --------------------------------------------------------------------------- #


class TestParseSearch:
    def test_returns_results_for_each_entry(self, search_tata: list[dict]) -> None:
        results = parse_search(search_tata)
        assert len(results) == len(search_tata)

    def test_tata_companies_present(self, search_tata: list[dict]) -> None:
        results = parse_search(search_tata)
        names = [r.name for r in results]
        assert any("Tata" in name for name in names)
        assert any("Tata Steel" in name for name in names)

    def test_symbols_extracted(self, search_tata: list[dict]) -> None:
        results = parse_search(search_tata)
        symbols = {r.symbol for r in results}
        assert "TATASTEEL" in symbols
        assert "TATAELXSI" in symbols
        # every result should have a non-None symbol parsed from its url
        assert all(r.symbol is not None for r in results)

    def test_ids_preserved(self, search_tata: list[dict]) -> None:
        results = parse_search(search_tata)
        by_symbol = {r.symbol: r for r in results}
        assert by_symbol["TATASTEEL"].id == 3373


# --------------------------------------------------------------------------- #
# parse_company_ref / parse_overview
# --------------------------------------------------------------------------- #


class TestParseCompanyRef:
    def test_name_contains_reliance(self, reliance_consolidated_html: str) -> None:
        ref = parse_company_ref(reliance_consolidated_html, symbol="RELIANCE")
        assert "Reliance" in ref.name

    def test_warehouse_id(self, reliance_consolidated_html: str) -> None:
        ref = parse_company_ref(reliance_consolidated_html, symbol="RELIANCE")
        assert ref.warehouse_id == 6598251

    def test_company_id(self, reliance_consolidated_html: str) -> None:
        ref = parse_company_ref(reliance_consolidated_html, symbol="RELIANCE")
        assert ref.company_id == 2726

    def test_symbol_passthrough(self, reliance_consolidated_html: str) -> None:
        ref = parse_company_ref(reliance_consolidated_html, symbol="RELIANCE")
        assert ref.symbol == "RELIANCE"


class TestParseOverview:
    def test_overview_name(self, reliance_consolidated_html: str) -> None:
        overview = parse_overview(reliance_consolidated_html, symbol="RELIANCE")
        assert "Reliance" in overview.ref.name

    def test_overview_ref_ids(self, reliance_consolidated_html: str) -> None:
        overview = parse_overview(reliance_consolidated_html, symbol="RELIANCE")
        assert overview.ref.warehouse_id == 6598251
        assert overview.ref.company_id == 2726

    def test_ratios_populated(self, reliance_consolidated_html: str) -> None:
        overview = parse_overview(reliance_consolidated_html, symbol="RELIANCE")
        ratios = overview.ratios
        assert ratios.market_cap is not None
        assert ratios.pe is not None
        assert ratios.roe is not None

    def test_ratios_values_reasonable(self, reliance_consolidated_html: str) -> None:
        overview = parse_overview(reliance_consolidated_html, symbol="RELIANCE")
        ratios = overview.ratios
        # market cap is in crores - should be a large number
        assert ratios.market_cap > 100_000
        # PE for Reliance fixture is ~22.0
        assert 0 < ratios.pe < 100
        assert 0 < ratios.roe < 100

    def test_cons_present(self, reliance_consolidated_html: str) -> None:
        overview = parse_overview(reliance_consolidated_html, symbol="RELIANCE")
        # the analysis section in the fixture has cons but no pros
        assert isinstance(overview.pros, list)
        assert isinstance(overview.cons, list)
        assert len(overview.cons) > 0


# --------------------------------------------------------------------------- #
# parse_financial_table
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "kind",
    ["quarters", "profit-loss", "balance-sheet", "cash-flow", "ratios"],
)
def test_parse_financial_table_all_kinds(reliance_consolidated_html: str, kind: str) -> None:
    table = parse_financial_table(reliance_consolidated_html, kind=kind)
    assert table is not None
    assert table.kind == kind
    assert len(table.columns) > 0
    assert len(table.rows) > 0
    # every row should have the same number of values as columns
    for row_name, values in table.rows.items():
        assert len(values) == len(table.columns), row_name


def test_parse_financial_table_quarters_numeric(reliance_consolidated_html: str) -> None:
    table = parse_financial_table(reliance_consolidated_html, kind="quarters")
    assert table is not None
    numeric = table.numeric()
    assert all(isinstance(v, (float, type(None))) for values in numeric.values() for v in values)
    # Sales row should be present and parse to floats
    sales_key = next((k for k in numeric if k.lower().startswith("sales")), None)
    assert sales_key is not None
    sales_values = numeric[sales_key]
    assert any(isinstance(v, float) for v in sales_values)


def test_parse_financial_table_unknown_section(reliance_consolidated_html: str) -> None:
    table = parse_financial_table(reliance_consolidated_html, kind="not-a-real-section")
    assert table is None


# --------------------------------------------------------------------------- #
# parse_shareholding
# --------------------------------------------------------------------------- #


class TestParseShareholding:
    def test_quarterly_table_exists(self, reliance_consolidated_html: str) -> None:
        shareholding = parse_shareholding(reliance_consolidated_html)
        assert shareholding is not None
        assert shareholding.quarterly is not None
        assert len(shareholding.quarterly.columns) > 0
        assert len(shareholding.quarterly.rows) > 0

    def test_yearly_table_exists(self, reliance_consolidated_html: str) -> None:
        shareholding = parse_shareholding(reliance_consolidated_html)
        assert shareholding is not None
        assert shareholding.yearly is not None
        assert len(shareholding.yearly.columns) > 0
        assert len(shareholding.yearly.rows) > 0


# --------------------------------------------------------------------------- #
# parse_documents
# --------------------------------------------------------------------------- #


class TestParseDocuments:
    def test_announcements_non_empty(self, reliance_consolidated_html: str) -> None:
        docs = parse_documents(reliance_consolidated_html, symbol="RELIANCE")
        assert docs.symbol == "RELIANCE"
        assert len(docs.announcements) > 0
        for link in docs.announcements:
            assert link.title
            assert link.url
            assert link.kind == "announcement"

    def test_annual_reports_non_empty(self, reliance_consolidated_html: str) -> None:
        docs = parse_documents(reliance_consolidated_html, symbol="RELIANCE")
        assert len(docs.annual_reports) > 0
        for link in docs.annual_reports:
            assert link.kind == "annual_report"

    def test_concalls_non_empty(self, reliance_consolidated_html: str) -> None:
        docs = parse_documents(reliance_consolidated_html, symbol="RELIANCE")
        assert len(docs.concalls) > 0
        allowed_kinds = {"concall_transcript", "concall_notes", "concall_ppt", "other"}
        for link in docs.concalls:
            assert link.kind in allowed_kinds


# --------------------------------------------------------------------------- #
# parse_peers_table
# --------------------------------------------------------------------------- #


class TestParsePeersTable:
    def test_peers_non_empty(self, reliance_peers_html: str) -> None:
        comparison = parse_peers_table(reliance_peers_html, symbol="RELIANCE")
        assert comparison.symbol == "RELIANCE"
        assert len(comparison.peers) > 0

    def test_median_row_present(self, reliance_peers_html: str) -> None:
        comparison = parse_peers_table(reliance_peers_html, symbol="RELIANCE")
        assert comparison.median is not None

    def test_peer_fields_parsed(self, reliance_peers_html: str) -> None:
        comparison = parse_peers_table(reliance_peers_html, symbol="RELIANCE")
        reliance_row = next((p for p in comparison.peers if "Reliance" in p.name), None)
        assert reliance_row is not None
        assert reliance_row.cmp == pytest.approx(1262.60)
        assert reliance_row.pe == pytest.approx(22.01)
        assert reliance_row.roce == pytest.approx(10.26)


# --------------------------------------------------------------------------- #
# parse_chart
# --------------------------------------------------------------------------- #


class TestParseChart:
    def test_point_count_approx_245(self, reliance_chart_365: dict) -> None:
        history = parse_chart(reliance_chart_365, symbol="RELIANCE", days=365)
        assert history.symbol == "RELIANCE"
        assert history.days == 365
        # ~245 trading days in a year; allow some slack
        assert 200 <= len(history.points) <= 280

    def test_dates_ascending(self, reliance_chart_365: dict) -> None:
        history = parse_chart(reliance_chart_365, symbol="RELIANCE", days=365)
        dates = [p.date for p in history.points]
        assert dates == sorted(dates)
        assert all(isinstance(d, dt.date) for d in dates)

    def test_close_prices_are_floats(self, reliance_chart_365: dict) -> None:
        history = parse_chart(reliance_chart_365, symbol="RELIANCE", days=365)
        assert all(isinstance(p.close, float) for p in history.points)
        assert all(p.close > 0 for p in history.points)

    def test_volume_is_int(self, reliance_chart_365: dict) -> None:
        history = parse_chart(reliance_chart_365, symbol="RELIANCE", days=365)
        volumes = [p.volume for p in history.points if p.volume is not None]
        assert len(volumes) > 0
        assert all(isinstance(v, int) for v in volumes)

    def test_dma_fields_populated(self, reliance_chart_365: dict) -> None:
        history = parse_chart(reliance_chart_365, symbol="RELIANCE", days=365)
        dma50_values = [p.dma50 for p in history.points if p.dma50 is not None]
        dma200_values = [p.dma200 for p in history.points if p.dma200 is not None]
        assert len(dma50_values) > 0
        assert len(dma200_values) > 0
