---
name: screener-ai-tool
description: Fetch and analyze Indian (NSE/BSE) stock data from screener.in — prices, fundamentals, technicals, peers, shareholding, corporate events/news. Use when user asks about Indian stocks, screener.in data, NSE/BSE fundamentals or technical analysis. Trigger: /screener
---

# screener-ai-tool

## When to use

Use this skill whenever the user asks about an Indian (NSE/BSE) listed
company: price/price history, fundamentals (P&L, balance sheet, cash flow,
ratios, quarterly results), technical indicators (SMA/EMA/RSI/MACD/Bollinger,
trend signals), peer comparisons, shareholding pattern, or corporate
events/news/announcements/concalls. Also use it to compare multiple stocks or
bulk-export data for a watchlist.

## How to use

There are two equivalent paths. Prefer the MCP tools if the `screener` MCP
server is connected; otherwise fall back to the CLI via Bash.

### Path 1 — MCP tools (`screener_*`)

If connected, call the tools directly. They return JSON dicts.

| Tool | Args | Notes |
| --- | --- | --- |
| `screener_search` | `query, limit=10` | Find symbol for a company name |
| `screener_price` | `symbol, days=365, limit=0` | `limit` truncates to most recent N points |
| `screener_overview` | `symbol` | Name, sector, key ratios, pros/cons |
| `screener_fundamentals` | `symbol, statement="profit-loss"` | `statement` ∈ quarters/profit-loss/balance-sheet/cash-flow/ratios |
| `screener_technical` | `symbol, days=365, include_series=False` | Latest indicators + signals dict |
| `screener_peers` | `symbol` | Peer table + median row |
| `screener_shareholding` | `symbol` | Quarterly + yearly holding pattern |
| `screener_events` | `symbol` | Announcements + corporate documents |
| `screener_news` | `symbol` | Announcements + credit ratings + concalls |
| `screener_snapshot` | `symbol, days=365` | Everything aggregated, fetched concurrently |
| `screener_bulk` | `symbols, dataset="price", days=365, concurrency=8` | Many symbols at once; per-symbol errors isolated |
| `screener_export` | `symbol, what="snapshot", fmt="json", out_path=""` | Write to file (json/csv/parquet) |
| `screener_login` | `email, password` | Use if results look truncated/rate-limited |
| `screener_auth_status` | — | Check current session |

### Path 2 — CLI via Bash

```bash
uv run --directory ~/Development/screener-ai-tool screener <command> [args...] --json
```

Always pass `--json` when the result will be parsed/used programmatically;
omit it for a human-readable rich table/summary. Symbols are NSE tickers,
e.g. `RELIANCE`, `TCS`, `INFY`, `TATASTEEL`.

Commands mirror the MCP tools 1:1: `search`, `price`, `overview`,
`fundamentals`, `technical`, `peers`, `shareholding`, `events`, `news`,
`snapshot`, `bulk`, `export`, plus `login`/`logout`/`auth-status`.

## Worked examples

### 1. Full analysis of RELIANCE (overview → fundamentals → technical → peers)

MCP:
```
screener_overview(symbol="RELIANCE")
screener_fundamentals(symbol="RELIANCE", statement="quarters")
screener_technical(symbol="RELIANCE", days=365)
screener_peers(symbol="RELIANCE")
```

CLI equivalent:
```bash
uv run --directory ~/Development/screener-ai-tool screener overview RELIANCE --json
uv run --directory ~/Development/screener-ai-tool screener fundamentals RELIANCE --statement quarters --json
uv run --directory ~/Development/screener-ai-tool screener technical RELIANCE --days 365 --json
uv run --directory ~/Development/screener-ai-tool screener peers RELIANCE --json
```

Then synthesize: current valuation (P/E, ROE, ROCE vs peers/median), recent
quarterly trend (sales/profit growth), and technical posture (RSI level,
MACD crossover, price vs DMA50/DMA200) into a concise summary.

### 2. Compare a basket of stocks via bulk

```bash
uv run --directory ~/Development/screener-ai-tool screener bulk RELIANCE TCS INFY HDFCBANK ICICIBANK \
  --dataset overview --json
```

or via MCP:
```
screener_bulk(symbols=["RELIANCE","TCS","INFY","HDFCBANK","ICICIBANK"], dataset="overview")
```

Result is `{symbol: overview | {"error": "..."}}`. Build a comparison table
(P/E, market cap, ROE, ROCE) from the successful entries; mention any
symbols that errored.

### 3. Export technical/price data to CSV for further analysis

```bash
uv run --directory ~/Development/screener-ai-tool screener export RELIANCE \
  --what price --fmt csv --out /tmp/reliance_price.csv
```

or via MCP:
```
screener_export(symbol="RELIANCE", what="price", fmt="csv", out_path="/tmp/reliance_price.csv")
```

## Login / rate-limit escalation

screener.in heavily throttles anonymous traffic (~50 page views/day). If
results come back empty, partial, or you see `RateLimitError`/HTTP 429
mentioned in errors:

1. Suggest the user run `screener login` (CLI prompts for email/password,
   hidden input), or set `SCREENER_EMAIL` / `SCREENER_PASSWORD` env vars and
   run `screener login`.
2. Or call `screener_login(email, password)` via MCP.
3. The session persists to `~/.screener-ai/session.json` and is reused
   automatically afterward — no need to log in again each session.
4. For large `bulk`/`snapshot` jobs, suggest lowering `--concurrency` (e.g.
   to 4) to stay polite to screener.in.

## Notes

- All numeric values are leniently parsed; missing data is `None`, never `0`
  — treat `None` as "data not available", not zero.
- `FinancialTable.rows` values are raw strings from screener.in; use the
  `.numeric()` helper (already applied in JSON exports where relevant) when
  doing math.
- Per-symbol failures in `bulk`/`snapshot` never abort the whole request —
  check for `{"error": ...}` entries per symbol.
