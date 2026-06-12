# screener-ai-tool — Architecture Spec (binding contract for all agents)

Python 3.12, `uv`-managed. Package: `screener_ai` under `src/`. All public APIs below are a
BINDING CONTRACT — implement exact names/signatures so independently-built modules integrate.

```
screener-ai-tool/
├── pyproject.toml            # already written — do not modify deps without need
├── SPEC.md                   # this file
├── README.md                 # QA agent
├── src/screener_ai/
│   ├── __init__.py           # exports ScreenerClient, ScreenerService, __version__
│   ├── exceptions.py         # core agent
│   ├── models.py             # core agent
│   ├── auth.py               # core agent
│   ├── client.py             # core agent
│   ├── parsers.py            # data agent
│   ├── indicators.py         # data agent
│   ├── service.py            # data agent
│   ├── bulk.py               # data agent
│   ├── export.py             # data agent
│   ├── cli.py                # interface agent
│   ├── mcp_server.py         # interface agent
│   └── __main__.py           # interface agent: `python -m screener_ai` -> cli
├── tests/
│   ├── fixtures/reliance_consolidated.html   # already saved
│   ├── unit/                 # QA agent (parsers, indicators, models, client w/ respx mocks)
│   ├── integration/          # QA agent (live, marked @pytest.mark.integration)
│   └── load/                 # QA agent (marked @pytest.mark.load)
└── skills/screener-ai-tool/SKILL.md          # QA agent
```

## screener.in endpoints (verified live 2026-06-11)

Base: `https://www.screener.in`. Always send browser-like headers:
`User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36`,
`Accept`, `Referer: https://www.screener.in/`. JSON endpoints also want `X-Requested-With: XMLHttpRequest`.

- Search: `GET /api/company/search/?q={q}` → `[{"id": 2726, "name": "Reliance Industries Ltd", "url": "/company/RELIANCE/consolidated/"}]`. Symbol = path segment after `/company/`.
- Company page: `GET /company/{symbol}/consolidated/` (or `/company/{symbol}/` standalone; if consolidated 404s or redirects, fall back). HTML contains:
  - `#top` / `.company-ratios` → name, current price, market cap, P/E, book value, div yield, ROCE, ROE, face value, high/low (each `li[data-source] .name/.value` pairs)
  - `data-warehouse-id="NNNN"` on a top element and `data-company-id` → ids
  - `section#quarters`, `#profit-loss`, `#balance-sheet`, `#cash-flow`, `#ratios` → each has `table.data-table`: header row = period columns, body rows = metric name + values. Numbers use `,` separators, `%` suffixes.
  - `section#shareholding` → quarterly + yearly tabs, same table format
  - `section#analysis` → pros/cons lists
  - `section#documents` → announcements list (title/url/date), annual reports, credit ratings (rating agency links), concalls (transcript/notes/ppt links)
  - `section#peers` is AJAX-loaded: `GET /api/company/{warehouse_id}/peers/` → HTML table fragment (parse like data-table; has S.No., Name, CMP, P/E, Mar Cap, Div Yld, NP Qtr, Qtr Profit Var, Sales Qtr, Qtr Sales Var, ROCE columns; last row = median)
- Chart: `GET /api/company/{company_id}/chart/?q={metrics}&days={days}` where metrics e.g. `Price-DMA50-DMA200-Volume` →
  `{"datasets": [{"metric": "Price", "label": "Price on NSE", "values": [["2026-05-12", "1364.00"], ...], "meta": {...}}, ...]}`.
  Volume dataset values may carry a 3rd element (delivery %). Other metric query values: `Price-DMA50-DMA200-Volume`, `PE-EPS`, `Market Cap to Sales` etc. `days` ∈ {30, 90, 180, 365, 1095, 1825, 3652, 10000}.
- Login: `GET /login/` → form has `csrfmiddlewaretoken`; `POST /login/` form-encoded `{username, password, csrfmiddlewaretoken}` with `Referer: https://www.screener.in/login/`, cookie jar carries `csrftoken`; success ⇒ `sessionid` cookie set + redirect to `/dash/`.
- Announcements (recent): in company HTML `#company-announcements-tab`. Plus NSE corporate filings linked out.

Rate limiting: be polite — default 2 req/s, burst 5. screener.in throttles anonymous users hard (~50 page views/day unauth shows prompts); authed sessions get more. On 429 → exponential backoff + honor Retry-After.

## exceptions.py (core agent)

```python
class ScreenerError(Exception): ...
class AuthenticationError(ScreenerError): ...     # login failed / session expired
class RateLimitError(ScreenerError): retry_after: float | None
class NotFoundError(ScreenerError): ...           # bad symbol
class ParseError(ScreenerError): ...
```

## models.py (core agent) — pydantic v2

```python
class SearchResult(BaseModel): id: int; name: str; url: str; symbol: str | None  # symbol parsed from url
class CompanyRef(BaseModel): symbol: str; name: str; company_id: int; warehouse_id: int | None; consolidated: bool
class PricePoint(BaseModel): date: dt.date; close: float; dma50: float | None; dma200: float | None; volume: int | None; delivery_pct: float | None
class PriceHistory(BaseModel): symbol: str; days: int; points: list[PricePoint]
class KeyRatios(BaseModel): market_cap: float|None; current_price: float|None; high_52w: float|None; low_52w: float|None; pe: float|None; book_value: float|None; dividend_yield: float|None; roce: float|None; roe: float|None; face_value: float|None; extras: dict[str, str] = {}
class CompanyOverview(BaseModel): ref: CompanyRef; about: str|None; website: str|None; bse_code: str|None; nse_code: str|None; sector: str|None; industry: str|None; ratios: KeyRatios; pros: list[str]; cons: list[str]
class FinancialTable(BaseModel): kind: Literal["quarters","profit-loss","balance-sheet","cash-flow","ratios"]; columns: list[str]; rows: dict[str, list[str|None]]  # raw strings preserved
  # + .numeric() -> dict[str, list[float|None]] helper (strip , % ₹)
class ShareholdingPattern(BaseModel): quarterly: FinancialTable | None; yearly: FinancialTable | None
class PeerRow(BaseModel): name: str; symbol: str|None; cmp: float|None; pe: float|None; market_cap: float|None; div_yield: float|None; np_qtr: float|None; qtr_profit_var: float|None; sales_qtr: float|None; qtr_sales_var: float|None; roce: float|None
class PeerComparison(BaseModel): symbol: str; peers: list[PeerRow]; median: PeerRow | None
class DocumentLink(BaseModel): title: str; url: str; date: str | None; kind: Literal["announcement","annual_report","credit_rating","concall_transcript","concall_notes","concall_ppt","other"]
class CorporateDocs(BaseModel): symbol: str; announcements: list[DocumentLink]; annual_reports: list[DocumentLink]; credit_ratings: list[DocumentLink]; concalls: list[DocumentLink]
class IndicatorSeries(BaseModel): name: str; params: dict; dates: list[dt.date]; values: list[float | None]            # aligned to dates
class MACDResult(BaseModel): macd: IndicatorSeries; signal: IndicatorSeries; histogram: IndicatorSeries
class BollingerResult(BaseModel): upper: IndicatorSeries; middle: IndicatorSeries; lower: IndicatorSeries
class TechnicalSnapshot(BaseModel):  # latest values + simple signals
    symbol: str; as_of: dt.date; close: float
    sma: dict[int, float|None]; ema: dict[int, float|None]; rsi14: float|None
    macd: dict[str, float|None]; bollinger: dict[str, float|None]
    signals: dict[str, str]   # e.g. {"rsi": "neutral", "macd": "bullish_crossover", "trend": "below_dma200"}
class TechnicalAnalysis(BaseModel): symbol: str; days: int; snapshot: TechnicalSnapshot; series: dict[str, IndicatorSeries] | None
class FullSnapshot(BaseModel): overview: CompanyOverview; quarters: FinancialTable|None; profit_loss: FinancialTable|None; balance_sheet: FinancialTable|None; cash_flow: FinancialTable|None; ratios: FinancialTable|None; shareholding: ShareholdingPattern|None; peers: PeerComparison|None; documents: CorporateDocs|None; technical: TechnicalSnapshot|None
```

## auth.py (core agent)

```python
DEFAULT_STATE_DIR = Path("~/.screener-ai").expanduser()
class SessionStore:                     # JSON file state_dir/session.json, chmod 600
    def load(self) -> dict[str, str]    # cookie name -> value
    def save(self, cookies: dict[str, str]) -> None
    def clear(self) -> None
async def login(client: "ScreenerClient", email: str, password: str) -> bool   # csrf dance, saves cookies on success
def has_session(store: SessionStore) -> bool
```

## client.py (core agent)

```python
class RateLimiter:        # token bucket, async
    def __init__(self, rate: float = 2.0, burst: int = 5): ...
    async def acquire(self) -> None

class ScreenerClient:
    BASE = "https://www.screener.in"
    def __init__(self, state_dir: Path | None = None, rate: float = 2.0, burst: int = 5,
                 max_retries: int = 3, timeout: float = 20.0): ...
    # httpx.AsyncClient with connection pooling (limits: max_connections=20, keepalive=10),
    # cookies loaded from SessionStore, retry w/ exp backoff + jitter on 429/5xx/transport errors;
    # RateLimitError raised after retries exhausted on 429; NotFoundError on 404.
    async def __aenter__ / __aexit__ / aclose()
    @property def is_authenticated(self) -> bool          # sessionid cookie present
    async def get_html(self, path: str, params: dict | None = None) -> str
    async def get_json(self, path: str, params: dict | None = None) -> Any
    async def search(self, query: str) -> list[SearchResult]
    async def company_html(self, symbol: str, consolidated: bool = True) -> str   # fallback standalone
    async def chart(self, company_id: int, metrics: str = "Price-DMA50-DMA200-Volume", days: int = 365) -> dict
    async def peers_html(self, warehouse_id: int) -> str
    async def login(self, email: str, password: str) -> bool                       # delegates to auth.login
    def logout(self) -> None
```

## parsers.py (data agent) — pure functions, BeautifulSoup + lxml

```python
def parse_search(payload: list[dict]) -> list[SearchResult]
def parse_company_ref(html: str, symbol: str) -> CompanyRef            # company_id from /api/company/{id}/ links or data attrs; warehouse_id from data-warehouse-id
def parse_overview(html: str, symbol: str) -> CompanyOverview
def parse_financial_table(html: str, kind: str) -> FinancialTable | None   # section id == kind
def parse_shareholding(html: str) -> ShareholdingPattern | None
def parse_documents(html: str, symbol: str) -> CorporateDocs
def parse_peers_table(fragment_html: str, symbol: str) -> PeerComparison
def parse_chart(payload: dict, symbol: str, days: int) -> PriceHistory
def to_float(s: str | None) -> float | None                            # "1,234.5%" -> 1234.5; "" / "--" -> None
```

## indicators.py (data agent) — pure python, no numpy needed (math ok), None-padded to input length

```python
def sma(values: list[float], period: int) -> list[float | None]
def ema(values: list[float], period: int) -> list[float | None]        # seed = SMA of first `period`
def rsi(values: list[float], period: int = 14) -> list[float | None]   # Wilder smoothing
def macd(values, fast=12, slow=26, signal=9) -> tuple[list, list, list] # macd, signal, hist
def bollinger(values, period=20, num_std=2.0) -> tuple[list, list, list] # upper, mid, lower
def stochastic(closes, period=14, smooth=3) -> list[float | None]       # %K smoothed (close-only variant)
def compute_snapshot(symbol: str, history: PriceHistory) -> TechnicalSnapshot
def compute_analysis(symbol: str, history: PriceHistory, include_series: bool = False) -> TechnicalAnalysis
```

## service.py (data agent) — high-level facade; the ONLY thing CLI/MCP call

```python
class ScreenerService:
    def __init__(self, client: ScreenerClient | None = None): ...      # creates own if None
    async def __aenter__/__aexit__/aclose()
    async def login(self, email: str, password: str) -> bool
    def auth_status(self) -> dict                                       # {"authenticated": bool, "state_dir": str}
    async def search(self, query: str, limit: int = 10) -> list[SearchResult]
    async def resolve(self, symbol: str) -> CompanyRef                  # cached per-instance (dict)
    async def price_history(self, symbol: str, days: int = 365) -> PriceHistory
    async def overview(self, symbol: str) -> CompanyOverview
    async def financials(self, symbol: str, statement: str = "profit-loss") -> FinancialTable   # kind validated
    async def shareholding(self, symbol: str) -> ShareholdingPattern
    async def peers(self, symbol: str) -> PeerComparison
    async def documents(self, symbol: str) -> CorporateDocs             # = events/news source
    async def technical(self, symbol: str, days: int = 365, include_series: bool = False) -> TechnicalAnalysis
    async def snapshot(self, symbol: str, days: int = 365) -> FullSnapshot     # gather concurrently
    # company page HTML fetched once then parsed many ways: cache last N=8 pages (symbol->html) per instance
```

## bulk.py (data agent)

```python
async def bulk_fetch(service: ScreenerService, symbols: list[str], dataset: str = "price",
                     days: int = 365, concurrency: int = 8,
                     on_progress: Callable[[str, bool], None] | None = None) -> dict[str, Any]
# dataset ∈ {"price","overview","technical","financials","snapshot"}; semaphore-bounded gather;
# returns {symbol: model | {"error": str}} — never raises for individual failures
```

## export.py (data agent)

```python
def export_data(data: Any, path: Path, fmt: Literal["json","csv","parquet"] = "json") -> Path
# pydantic models -> model_dump(mode="json"); PriceHistory/FinancialTable/bulk dicts get tabular CSV/parquet via pandas
```

## cli.py (interface agent) — typer + rich; entry `screener`

Global opts: `--json` (raw JSON out), `--days`, `--consolidated/--standalone` where relevant.
Commands (names exact):
- `screener login [--email E]` (prompts for password, hidden; or env SCREENER_EMAIL/SCREENER_PASSWORD)
- `screener logout`, `screener auth-status`
- `screener search QUERY`
- `screener price SYMBOL [--days 365] [--limit 30]` (rich table; latest rows)
- `screener fundamentals SYMBOL [--statement profit-loss|quarters|balance-sheet|cash-flow|ratios]`
- `screener overview SYMBOL`
- `screener technical SYMBOL [--days 365] [--series]`
- `screener events SYMBOL` (announcements + corporate docs), `screener news SYMBOL` (alias view: announcements + credit ratings + concalls)
- `screener peers SYMBOL`, `screener shareholding SYMBOL`
- `screener snapshot SYMBOL`
- `screener bulk SYMBOLS... [--dataset price] [--concurrency 8] [--out FILE]`
- `screener export SYMBOL [--what price|fundamentals|snapshot] [--fmt json|csv|parquet] [--out FILE]`
- `screener serve [--transport stdio|http] [--host 127.0.0.1] [--port 8631]`
All async commands wrap `asyncio.run`. Errors → stderr message + exit code 1 (auth → suggest `screener login`).

## mcp_server.py (interface agent)

Use `mcp` python SDK `FastMCP` (package `mcp[cli]`). Server name `screener`. One shared ScreenerService.
Tools (exact names, all return JSON-serializable dicts via model_dump):
`screener_login(email, password)`, `screener_auth_status()`, `screener_search(query, limit=10)`,
`screener_price(symbol, days=365, limit=0)`, `screener_overview(symbol)`,
`screener_fundamentals(symbol, statement="profit-loss")`, `screener_technical(symbol, days=365, include_series=False)`,
`screener_peers(symbol)`, `screener_shareholding(symbol)`, `screener_events(symbol)`, `screener_news(symbol)`,
`screener_snapshot(symbol, days=365)`, `screener_bulk(symbols: list[str], dataset="price", days=365, concurrency=8)`,
`screener_export(symbol, what="snapshot", fmt="json", out_path="")`.
Docstrings = tool descriptions (LLM-facing, concise, note login tool exists for rate-limit escalation).
`run(transport="stdio")` default; HTTP: `mcp.run(transport="streamable-http")` mounted with host/port settings (FastMCP settings) — `screener serve --transport http`.

## Conventions
- Type hints everywhere, `from __future__ import annotations`.
- Logging: `logging.getLogger("screener_ai...")`, no prints in library code. CLI configures level via `-v`.
- Never log credentials/cookies.
- All numbers parsed leniently; missing → None, never 0.
- Tests must not hit network unless marked integration/load.
