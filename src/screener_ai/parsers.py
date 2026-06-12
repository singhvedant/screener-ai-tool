"""Pure parsing functions that turn screener.in HTML/JSON into pydantic models.

All parsers are defensive: missing sections/elements result in ``None`` or empty
collections rather than raising. ``BeautifulSoup`` with the ``lxml`` parser is used
throughout for speed and leniency.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Any

from bs4 import BeautifulSoup, Tag

from .models import (
    CompanyOverview,
    CompanyRef,
    CorporateDocs,
    DocumentLink,
    FinancialTable,
    KeyRatios,
    PeerComparison,
    PeerRow,
    PriceHistory,
    PricePoint,
    SearchResult,
    ShareholdingPattern,
)

logger = logging.getLogger("screener_ai.parsers")

_FINANCIAL_SECTION_IDS = {
    "quarters",
    "profit-loss",
    "balance-sheet",
    "cash-flow",
    "ratios",
}


def to_float(s: str | None) -> float | None:
    """Convert screener-style numeric strings to ``float``.

    Handles thousands separators (``,``), percentage signs, currency symbols
    (``₹``), units like ``Cr.``, surrounding whitespace, and placeholders such
    as ``""`` or ``"--"`` (which yield ``None``).
    """
    if s is None:
        return None
    text = s.strip()
    if not text:
        return None
    # Remove currency symbols, percent signs and common unit suffixes.
    text = text.replace("₹", "").replace(",", "").replace("%", "")
    text = text.replace("Cr.", "").replace("Cr", "")
    text = text.strip()
    if not text or text in {"-", "--", "—", "N/A", "NA"}:
        return None
    # Some values look like "1,612 / 1,254" (high/low) — caller should split
    # those before calling to_float; if we still see a slash, take the first
    # token as a best effort.
    if "/" in text:
        text = text.split("/")[0].strip()
    try:
        return float(text)
    except ValueError:
        logger.debug("to_float: could not parse %r", s)
        return None


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _symbol_from_url(url: str) -> str | None:
    match = re.search(r"/company/([^/]+)/?", url)
    if match:
        return match.group(1)
    return None


def parse_search(payload: list[dict]) -> list[SearchResult]:
    """Parse the JSON payload from ``/api/company/search/``."""
    results: list[SearchResult] = []
    for item in payload or []:
        try:
            url = item.get("url", "")
            symbol = _symbol_from_url(url)
            results.append(
                SearchResult(
                    id=item.get("id"),
                    name=item.get("name", ""),
                    url=url,
                    symbol=symbol,
                )
            )
        except Exception:  # pragma: no cover - defensive
            logger.debug("parse_search: skipping malformed item %r", item)
            continue
    return results


def parse_company_ref(html: str, symbol: str) -> CompanyRef:
    """Parse the company id / warehouse id / name from a company page."""
    soup = _soup(html)

    name = symbol
    h1 = soup.select_one("#top h1") or soup.find("h1")
    if h1:
        text = h1.get_text(strip=True)
        if text:
            name = text

    warehouse_id: int | None = None
    warehouse_el = soup.find(attrs={"data-warehouse-id": True})
    if warehouse_el is not None:
        try:
            warehouse_id = int(str(warehouse_el.get("data-warehouse-id")).strip())
        except (TypeError, ValueError):
            warehouse_id = None

    company_id: int | None = None
    company_id_el = soup.find(attrs={"data-company-id": True})
    if company_id_el is not None:
        try:
            company_id = int(str(company_id_el.get("data-company-id")).strip())
        except (TypeError, ValueError):
            company_id = None

    if company_id is None:
        match = re.search(r"/api/company/(\d+)/", html)
        if match:
            company_id = int(match.group(1))

    consolidated = "/consolidated/" in html or bool(
        soup.find("a", string=re.compile(r"consolidated", re.I))
    )

    return CompanyRef(
        symbol=symbol,
        name=name,
        company_id=company_id if company_id is not None else 0,
        warehouse_id=warehouse_id,
        consolidated=consolidated,
    )


def _parse_high_low(value: str) -> tuple[float | None, float | None]:
    if "/" not in value:
        return None, None
    parts = value.split("/", 1)
    high = to_float(parts[0])
    low = to_float(parts[1])
    return high, low


_RATIO_NAME_MAP = {
    "Market Cap": "market_cap",
    "Current Price": "current_price",
    "Stock P/E": "pe",
    "Book Value": "book_value",
    "Dividend Yield": "dividend_yield",
    "ROCE": "roce",
    "ROE": "roe",
    "Face Value": "face_value",
}


def _parse_key_ratios(soup: BeautifulSoup) -> KeyRatios:
    fields: dict[str, float | None] = {
        "market_cap": None,
        "current_price": None,
        "high_52w": None,
        "low_52w": None,
        "pe": None,
        "book_value": None,
        "dividend_yield": None,
        "roce": None,
        "roe": None,
        "face_value": None,
    }
    extras: dict[str, str] = {}

    ratios_el = soup.select_one(".company-ratios")
    if ratios_el is None:
        return KeyRatios(**fields, extras=extras)

    for li in ratios_el.select("li"):
        name_el = li.select_one(".name")
        value_el = li.select_one(".value")
        if name_el is None or value_el is None:
            continue
        name = name_el.get_text(strip=True)
        value_text = value_el.get_text(" ", strip=True)

        if name == "High / Low":
            high, low = _parse_high_low(value_text)
            fields["high_52w"] = high
            fields["low_52w"] = low
            continue

        key = _RATIO_NAME_MAP.get(name)
        if key is not None:
            fields[key] = to_float(value_text)
        else:
            extras[name] = value_text

    return KeyRatios(**fields, extras=extras)


def _clean_metric_name(td: Tag) -> str:
    """Extract a metric/row name from the first ``<td>`` of a data table row.

    Strips trailing ``+`` expand markers and button artifacts.
    """
    text = td.get_text(" ", strip=True)
    # Remove trailing "+" (sub-item expander) possibly with surrounding spaces.
    text = re.sub(r"\s*\+\s*$", "", text)
    return text.strip()


def parse_overview(html: str, symbol: str) -> CompanyOverview:
    """Parse the high-level company overview (about, ratios, pros/cons, etc.)."""
    soup = _soup(html)
    ref = parse_company_ref(html, symbol)
    ratios = _parse_key_ratios(soup)

    about: str | None = None
    about_el = soup.select_one(".company-profile .sub.show-more-box.about")
    if about_el is not None:
        text = about_el.get_text(" ", strip=True)
        about = text or None

    website: str | None = None
    bse_code: str | None = None
    nse_code: str | None = None
    links_el = soup.select_one(".company-links")
    if links_el is not None:
        for a in links_el.select("a[href]"):
            href = a.get("href", "")
            label = a.get_text(strip=True).lower()
            if "bseindia.com" in href:
                match = re.search(r"/(\d{5,6})/?(?:$|[/?#])", href)
                if match:
                    bse_code = match.group(1)
            elif "nseindia.com" in href:
                match = re.search(r"[?&]symbol=([A-Za-z0-9&]+)", href)
                if match:
                    nse_code = match.group(1)
            elif label == "website" or (website is None and "bseindia" not in href and "nseindia" not in href):
                website = href

    sector: str | None = None
    industry: str | None = None
    for a in soup.select('a[title="Sector"]'):
        sector = a.get_text(strip=True)
        break
    for a in soup.select('a[title="Industry"]'):
        industry = a.get_text(strip=True)
        break

    pros: list[str] = []
    cons: list[str] = []
    analysis = soup.find(id="analysis")
    if analysis is not None:
        pros_el = analysis.select_one(".pros")
        cons_el = analysis.select_one(".cons")
        if pros_el is not None:
            pros = [li.get_text(strip=True) for li in pros_el.select("li")]
        if cons_el is not None:
            cons = [li.get_text(strip=True) for li in cons_el.select("li")]

    return CompanyOverview(
        ref=ref,
        about=about,
        website=website,
        bse_code=bse_code,
        nse_code=nse_code,
        sector=sector,
        industry=industry,
        ratios=ratios,
        pros=pros,
        cons=cons,
    )


def parse_financial_table(html: str, kind: str) -> FinancialTable | None:
    """Parse one of the financial statement tables (section id == kind)."""
    if kind not in _FINANCIAL_SECTION_IDS:
        return None

    soup = _soup(html)
    section = soup.find(id=kind)
    if section is None:
        return None

    table = section.select_one("table.data-table")
    if table is None:
        return None

    thead = table.select_one("thead")
    if thead is None:
        return None

    header_cells = thead.select("th")
    columns = [th.get_text(" ", strip=True) for th in header_cells]
    # Drop the leading empty column (row-label column).
    if columns and columns[0] == "":
        columns = columns[1:]

    tbody = table.select_one("tbody")
    rows: dict[str, list[str | None]] = {}
    if tbody is not None:
        for tr in tbody.select("tr"):
            tds = tr.select("td")
            if not tds:
                continue
            name = _clean_metric_name(tds[0])
            values: list[str | None] = []
            for td in tds[1:]:
                text = td.get_text(" ", strip=True)
                values.append(text if text != "" else None)
            rows[name] = values

    return FinancialTable(kind=kind, columns=columns, rows=rows)


def _parse_shareholding_table(div: Tag | None) -> FinancialTable | None:
    if div is None:
        return None
    table = div.select_one("table.data-table")
    if table is None:
        return None

    thead = table.select_one("thead")
    if thead is None:
        return None
    columns = [th.get_text(" ", strip=True) for th in thead.select("th")]
    if columns and columns[0] == "":
        columns = columns[1:]

    tbody = table.select_one("tbody")
    rows: dict[str, list[str | None]] = {}
    if tbody is not None:
        for tr in tbody.select("tr"):
            tds = tr.select("td")
            if not tds:
                continue
            name = _clean_metric_name(tds[0])
            values: list[str | None] = []
            for td in tds[1:]:
                text = td.get_text(" ", strip=True)
                values.append(text if text != "" else None)
            rows[name] = values

    return FinancialTable(kind="ratios", columns=columns, rows=rows)


def parse_shareholding(html: str) -> ShareholdingPattern | None:
    """Parse the shareholding pattern section (quarterly + yearly tabs)."""
    soup = _soup(html)
    section = soup.find(id="shareholding")
    if section is None:
        return None

    quarterly_div = section.select_one("#quarterly-shp")
    yearly_div = section.select_one("#yearly-shp")

    quarterly = _parse_shareholding_table(quarterly_div)
    yearly = _parse_shareholding_table(yearly_div)

    if quarterly is None and yearly is None:
        return None

    if quarterly is not None:
        quarterly = FinancialTable(kind="quarters", columns=quarterly.columns, rows=quarterly.rows)
    if yearly is not None:
        yearly = FinancialTable(kind="quarters", columns=yearly.columns, rows=yearly.rows)

    return ShareholdingPattern(quarterly=quarterly, yearly=yearly)


_DATE_PREFIX_RE = re.compile(r"^\s*([A-Za-z0-9]+(?:\s+[A-Za-z]+)?)\s*-\s*(.*)$", re.S)


def _split_date_text(text: str) -> tuple[str | None, str]:
    """Split a screener "date - description" string into ``(date, rest)``."""
    match = _DATE_PREFIX_RE.match(text)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return None, text.strip()


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_announcement_links(container: Tag) -> list[DocumentLink]:
    links: list[DocumentLink] = []
    for li in container.select("li"):
        a = li.find("a", href=True)
        if a is None:
            continue
        href = a.get("href", "")
        sub = a.find("div")
        date_str: str | None = None
        if sub is not None:
            sub_text = sub.get_text(" ", strip=True)
            date_str, _ = _split_date_text(sub_text)
            sub_copy_text = a.get_text(" ", strip=True)
            # Title is everything in <a> minus the sub div's text.
            title = sub_copy_text[: sub_copy_text.rfind(sub_text)].strip() if sub_text else sub_copy_text
            if not title:
                title = sub_copy_text
        else:
            title = a.get_text(" ", strip=True)
        title = _normalize_whitespace(title)
        if not title:
            continue
        links.append(DocumentLink(title=title, url=href, date=date_str, kind="announcement"))
    return links


def _parse_simple_links(container: Tag, kind: str) -> list[DocumentLink]:
    links: list[DocumentLink] = []
    for li in container.select("li"):
        a = li.find("a", href=True)
        if a is None:
            continue
        href = a.get("href", "")
        sub = a.find("div")
        date_str: str | None = None
        title: str
        if sub is not None:
            sub_text = sub.get_text(" ", strip=True)
            full_text = a.get_text(" ", strip=True)
            title = full_text[: full_text.rfind(sub_text)].strip() if sub_text else full_text
            if not title:
                title = full_text
            # Annual report dates are like "from bse" (no real date); credit
            # rating dates are like "30 Mar from crisil".
            if " from " in sub_text:
                date_str = sub_text.split(" from ")[0].strip() or None
            else:
                date_str = sub_text or None
        else:
            title = a.get_text(" ", strip=True)
        title = _normalize_whitespace(title)
        if not title:
            continue
        links.append(DocumentLink(title=title, url=href, date=date_str, kind=kind))
    return links


def _parse_concalls(container: Tag) -> list[DocumentLink]:
    links: list[DocumentLink] = []
    for li in container.select("li"):
        date_el = li.find("div", class_=lambda c: c and "nowrap" in c)
        date_str = date_el.get_text(strip=True) if date_el is not None else None

        for a in li.select("a.concall-link"):
            href = a.get("href")
            if not href:
                continue
            title = a.get_text(strip=True)
            kind = "other"
            if title.lower().startswith("transcript"):
                kind = "concall_transcript"
            elif "ppt" in title.lower():
                kind = "concall_ppt"
            elif "notes" in title.lower() or "summary" in title.lower():
                kind = "concall_notes"
            links.append(DocumentLink(title=title, url=href, date=date_str, kind=kind))

        for button in li.select("button.concall-link"):
            url = button.get("data-url")
            if not url:
                continue
            title = button.get_text(strip=True)
            kind = "concall_notes" if ("notes" in title.lower() or "summary" in title.lower()) else "other"
            links.append(DocumentLink(title=title, url=url, date=date_str, kind=kind))

    return links


def parse_documents(html: str, symbol: str) -> CorporateDocs:
    """Parse the documents section: announcements, annual reports, ratings, concalls."""
    soup = _soup(html)
    section = soup.find(id="documents")

    announcements: list[DocumentLink] = []
    annual_reports: list[DocumentLink] = []
    credit_ratings: list[DocumentLink] = []
    concalls: list[DocumentLink] = []

    if section is not None:
        ann_tab = section.select_one("#company-announcements-tab")
        if ann_tab is not None:
            ul = ann_tab.select_one("ul.list-links")
            if ul is not None:
                announcements = _parse_announcement_links(ul)

        for div in section.select("div.documents"):
            h3 = div.find("h3")
            if h3 is None:
                continue
            label = h3.get_text(strip=True).lower()
            ul = div.select_one("ul.list-links")
            if ul is None:
                continue
            if "annual" in label:
                annual_reports = _parse_simple_links(ul, "annual_report")
            elif "credit" in label:
                credit_ratings = _parse_simple_links(ul, "credit_rating")
            elif "concall" in label:
                concalls = _parse_concalls(ul)

    return CorporateDocs(
        symbol=symbol,
        announcements=announcements,
        annual_reports=annual_reports,
        credit_ratings=credit_ratings,
        concalls=concalls,
    )


def parse_peers_table(fragment_html: str, symbol: str) -> PeerComparison:
    """Parse the AJAX peers table fragment into a :class:`PeerComparison`."""
    soup = _soup(fragment_html)
    table = soup.select_one("table.data-table")

    peers: list[PeerRow] = []
    median: PeerRow | None = None

    if table is None:
        return PeerComparison(symbol=symbol, peers=peers, median=median)

    tbody = table.find("tbody")
    body_rows = tbody.select("tr") if tbody is not None else table.select("tr")

    header_row = body_rows[0] if body_rows else None
    data_rows = body_rows[1:] if header_row is not None else []

    def _row_to_peer(tds: list[Tag]) -> PeerRow | None:
        # Expect: S.No., Name, CMP, P/E, Mar Cap, Div Yld, NP Qtr, Qtr Profit Var,
        # Sales Qtr, Qtr Sales Var, ROCE
        if len(tds) < 11:
            return None
        name_cell = tds[1]
        a = name_cell.find("a")
        if a is not None:
            name = a.get_text(strip=True)
            peer_symbol = _symbol_from_url(a.get("href", ""))
        else:
            name = name_cell.get_text(strip=True)
            peer_symbol = None
        return PeerRow(
            name=name,
            symbol=peer_symbol,
            cmp=to_float(tds[2].get_text(strip=True)),
            pe=to_float(tds[3].get_text(strip=True)),
            market_cap=to_float(tds[4].get_text(strip=True)),
            div_yield=to_float(tds[5].get_text(strip=True)),
            np_qtr=to_float(tds[6].get_text(strip=True)),
            qtr_profit_var=to_float(tds[7].get_text(strip=True)),
            sales_qtr=to_float(tds[8].get_text(strip=True)),
            qtr_sales_var=to_float(tds[9].get_text(strip=True)),
            roce=to_float(tds[10].get_text(strip=True)),
        )

    for tr in data_rows:
        tds = tr.select("td")
        peer = _row_to_peer(tds)
        if peer is not None:
            peers.append(peer)

    tfoot = table.find("tfoot")
    if tfoot is not None:
        for tr in tfoot.select("tr"):
            tds = tr.select("td")
            if len(tds) < 11:
                continue
            text_cell = tds[1].get_text(strip=True)
            median = PeerRow(
                name=text_cell or "Median",
                symbol=None,
                cmp=to_float(tds[2].get_text(strip=True)),
                pe=to_float(tds[3].get_text(strip=True)),
                market_cap=to_float(tds[4].get_text(strip=True)),
                div_yield=to_float(tds[5].get_text(strip=True)),
                np_qtr=to_float(tds[6].get_text(strip=True)),
                qtr_profit_var=to_float(tds[7].get_text(strip=True)),
                sales_qtr=to_float(tds[8].get_text(strip=True)),
                qtr_sales_var=to_float(tds[9].get_text(strip=True)),
                roce=to_float(tds[10].get_text(strip=True)),
            )
            break

    return PeerComparison(symbol=symbol, peers=peers, median=median)


def _parse_date(value: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def parse_chart(payload: dict, symbol: str, days: int) -> PriceHistory:
    """Merge the chart datasets (Price/DMA50/DMA200/Volume/...) by date."""
    points: dict[dt.date, dict[str, Any]] = {}

    for dataset in (payload or {}).get("datasets", []):
        metric = dataset.get("metric")
        values = dataset.get("values", [])
        for entry in values:
            if not entry:
                continue
            date_str = entry[0]
            date = _parse_date(date_str)
            if date is None:
                continue
            row = points.setdefault(date, {})
            if metric == "Price":
                row["close"] = to_float(str(entry[1])) if len(entry) > 1 else None
            elif metric == "DMA50":
                row["dma50"] = to_float(str(entry[1])) if len(entry) > 1 else None
            elif metric == "DMA200":
                row["dma200"] = to_float(str(entry[1])) if len(entry) > 1 else None
            elif metric == "Volume":
                if len(entry) > 1:
                    try:
                        row["volume"] = int(entry[1])
                    except (TypeError, ValueError):
                        row["volume"] = to_float(str(entry[1]))
                if len(entry) > 2:
                    extra = entry[2]
                    if isinstance(extra, dict):
                        delivery = extra.get("delivery")
                        row["delivery_pct"] = to_float(str(delivery)) if delivery is not None else None
                    else:
                        row["delivery_pct"] = to_float(str(extra))

    price_points: list[PricePoint] = []
    for date in sorted(points.keys()):
        row = points[date]
        if "close" not in row:
            # A row only has DMA/Volume data without a price — skip, since
            # close is required.
            continue
        price_points.append(
            PricePoint(
                date=date,
                close=row.get("close"),
                dma50=row.get("dma50"),
                dma200=row.get("dma200"),
                volume=row.get("volume"),
                delivery_pct=row.get("delivery_pct"),
            )
        )

    return PriceHistory(symbol=symbol, days=days, points=price_points)
