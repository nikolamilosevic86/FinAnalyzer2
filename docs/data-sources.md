# Data Sources & Pipeline

← [Documentation index](index.md) · Related: [Architecture](architecture.md) · [Operations](operations.md)

FinAnalyzer 2 runs on **free-tier data only** (locked decision, 2026-12-21). This document lists the providers per data domain, the rate-limit math behind the 4-hour refresh budget, the provider verification protocol, the storage schema, and the scheduled ingestion jobs.

## 1. Data domains & sources

Sources were verified against vendor documentation and live issue trackers as of 2026-12-21. **Stability** reflects observed reliability of the free tier for bulk use: 🟢 stable (documented limits, no auth churn), 🟡 usable with care (rate limits or known endpoint breakage), 🔴 not viable for bulk.

| Domain | Fields | Primary source | Fallback(s) | Refresh | Stability |
|--------|--------|----------------|-------------|---------|-----------|
| Universe & metadata | ticker, name, exchange, sector, industry, index membership, reporting currency | **SEC EDGAR** `company_tickers_exchange.json` screened to Nasdaq/NYSE/NYSE American/CBOE (OTC excluded; US; free, no auth) + S&P 500 / Nasdaq-100 / Euro Stoxx 50 / DAX constituent lists (Wikipedia index pages — S&P 500 sets `is_sp500` and the GICS sector; the Nasdaq-100 list comes from the German/Spanish article, which carries the ticker symbols, and sets `is_nasdaq100`) | Nasdaq screener CSV, yfinance profile | Weekly | 🟢 |
| Prices | OHLCV daily, splits, dividends | **Yahoo v8 chart API** direct (`yahoo_chart` provider — no cookie/crumb handshake, survives yfinance session rate limits; daily bars, up to 10 years on the first refresh) | yfinance `history()`; Stooq CSV (⚠ now behind bot-check) and Alpha Vantage (25 req/day free — 🔴 for bulk) are not wired | Daily | 🟡 |
| ML training history | monthly close / total-return close / high / dividends since 1990, split events, first-reported annual SEC facts with original filing dates, S&P 500 entry dates | **Yahoo chart** monthly bars (`interval=1mo`, explicit `period1/period2`) + **SEC EDGAR** `companyfacts` (every year, earliest filing per fact) + Wikipedia S&P 500 "Date added" | — (European names fall back to the statement store with a 90-day filing lag and are not trained on) | ML run: all tickers; full refresh: missing or stale tickers | 🟡 |
| Fundamentals (snapshot) | market cap, P/E, fwd P/E, P/B, P/S, EPS, dividend yield, beta, 52w range, book value | **yfinance** `info`/`fast_info` | Statement-derived ratios (`derived_fundamentals` job: EDGAR statements + Yahoo chart close/dividends), gaps filled from Yahoo quoteSummary (`yahoo_quote`, cookie + crumb), Finnhub `/stock/metric` (free), FMP (key) | Daily | 🟡 |
| Fundamentals (statements) | income statement, balance sheet, cash flow (annual, latest 5 fiscal years, restated values) | **SEC EDGAR XBRL** — per-ticker `companyfacts` API (US; free, no auth, 10 req/s shared by all EDGAR calls) | **Yahoo fundamentals-timeseries** (`YahooStatementsProvider`) — primary for European names and fallback for US names EDGAR lacks (annual revenue/income/balance/cash-flow, mapped to us-gaap concepts; no key or crumb needed) | Quarterly | 🟡 |
| Analyst data | consensus rating, rating distribution, target mean/median/low/high, analyst count, revisions | **Finnhub** `/stock/recommendation` (US; free) + **yfinance** `analyst_price_targets` (all markets) | **Yahoo quoteSummary** (`yahoo_quote`, keyless cookie+crumb: rating buckets, target mean, analyst count — all markets); yfinance for European names (Finnhub recommendations are US-focused) | Daily | 🟡 |
| News | title, summary, URL, publisher, publish datetime, tickers | **Finnhub** `/company-news` (US; free: 1 yr history + real-time) | Yahoo search API → headline RSS (`yahoo_news` provider, no crumb needed), yfinance `get_news` — **primary for European names** (Finnhub company news is North-America-only), GDELT for breadth | Hourly (US) / 4-hourly (EU) | 🟢 |
| Executives & insiders | officers (name/title/age), insider transactions | **Finnhub** `/stock/insider-transactions` (free) + **SEC EDGAR** Form 3/4/5 | yfinance `info` (companyOfficers), `insider_transactions`, FMP | Weekly | 🟢 |
| Earnings calendar | next earnings date, EPS/revenue estimates | **Finnhub** `/calendar/earnings` (free: 1 month history + updates) | yfinance calendar, FMP | Daily | 🟢 |
| FX rates | daily EURUSD, GBPUSD, CHFUSD, SEKUSD (display conversion) | **Yahoo chart** FX pairs (`EURUSD=X`, …) | yfinance | Daily | 🟢 |
| Bond yields | AAA corporate bond yield (Graham formula input) | **FRED** `AAA` series (free API key, documented limits) | yfinance `^Y` indices | Weekly | 🟢 |
| Peer groups | peer ticker lists per company | **Finnhub** `/stock/peers` (free) | sector/industry grouping computed locally from `company` table | Weekly | 🟢 |

**Why this split.** The most stable free sources are the ones with documented, contractual limits and no scraping surface: SEC EDGAR (10 req/s, no API key, nightly bulk ZIPs, real-time JSON APIs) and Finnhub free tier (60 calls/min, documented per-endpoint free coverage). yfinance remains the pragmatic choice for prices and quote-level fundamentals because nothing free matches its breadth, but it is an unofficial scraper of Yahoo endpoints — it breaks silently and often — so it is never the sole source for any domain.

## 2. Rate-limit math (why the refresh budget is 4 h)

The binding constraint is the fundamentals snapshot: ~3,100 tickers × 1 `info` call each. yfinance has no documented limit, but Yahoo throttles aggressively; empirically ~1–2 req/s sustained is safe → **25–50 min**. Finnhub free tier is 60 calls/min = 3,600/h; news (hourly, incremental) and analyst data (daily) fit comfortably. EDGAR statements come from one nightly bulk ZIP (~1–2 GB), not per-ticker calls. Prices: `yf.download` batches ~50 tickers/request → ~60 requests for the full universe. Total sequential worst case ≈ 2–3 h; the 4 h budget includes retries and backoff.

v1 is **free-tier only**. If refresh times become painful, FMP Starter (~$19/mo, 300 req/min) is the documented upgrade path — a latency purchase, not a coverage purchase.

## 3. Provider verification protocol (contract tests)

Every provider implementation ships with a **contract test suite** run nightly in CI and on a schedule in production:

1. **Golden tickers**: a fixed set of 10 tickers spanning sectors (AAPL, JPM, XOM, UNH, …) must return schema-valid, non-empty, fresh data for every domain the provider claims.
2. **Schema assertions**: response fields match the provider's documented schema (catches silent field renames).
3. **Freshness assertion**: latest price date ≤ 1 trading day old; latest news ≤ 24 h old.
4. **Failure-mode assertions**: a deliberately invalid ticker must raise a typed error (verifies the provider distinguishes "no data" from "error", per yfinance #3119).

A provider failing its contract test is automatically demoted in the `ProviderChain` priority order and flagged in `/api/v1/admin/health`.

## 4. Known-broken / constrained endpoints (as of 2026-12-21)

| Endpoint | Status | Design consequence |
|----------|--------|--------------------|
| yfinance analyst upgrades/downgrades (`get_upgrades_downgrades`) | **Broken since 2026-11-12** (issue #3061) | Rating *revision trend* computed from Finnhub recommendation history instead; yfinance used only for price targets |
| yfinance `quarterly_financials` EPS rows | **Missing fields** (issue #3083) | Statements sourced from EDGAR XBRL, not yfinance |
| yfinance cookie/SSL failures | Recurring (`Invalid Cookie` #2495, curl SSL #2463) | curl_cffi pinned version; retry with backoff; never sole source |
| yfinance silent error-as-data | Documented (#3119) | Response validation in every ingestion step |
| Alpha Vantage free tier | 25 requests/day — unusable for a ~3,100-ticker universe | Dropped from fallback chain except as last-resort single-ticker fallback |
| Stooq bulk CSV | Now behind JavaScript bot-check | Dropped from v1; revisit if it stabilizes |
| Finnhub price targets | Premium-only | Price targets from yfinance (all markets); rating distribution from Finnhub free (US) |
| Finnhub `/company-news`, `/stock/recommendation` | **North-America-only coverage** | European names route to yfinance news / yfinance analyst data |
| Finnhub company profile v1, executives, financial statements | Premium-only | Officers from yfinance; statements from EDGAR |

## 5. Licensing & terms

- **SEC EDGAR**: US-government data, free for any use; requires a declared `User-Agent` header and ≤ 10 req/s. No CORS — server-side access only (fine: all ingestion is backend).
- **Finnhub free tier**: personal-use license, 60 calls/min hard cap; exceeding returns HTTP 429. Attribution required in the UI data-source footer.
- **yfinance**: explicitly "intended for research and educational purposes", personal use per Yahoo's terms — acceptable for this single-user/small-team tool; not licensed for redistribution or commercial resale. This constraint is a stated product boundary.
- **FMP / paid tiers**: not used in v1. If adopted later, commercial-use terms apply; keys via env vars only.

## 6. European coverage (Euro Stoxx 50 + DAX) & currency handling

The universe includes ~90 European large caps (Euro Stoxx 50 + DAX 40). Per-domain adjustments:

| Domain | US path | European path |
|---|---|---|
| Universe | EDGAR ticker files | Constituent lists from Wikipedia index pages (weekly), joined with yfinance profiles for sector/industry |
| Statements | EDGAR XBRL (authoritative) | Yahoo fundamentals-timeseries (`yahoo_statements`; annual, mapped to us-gaap concepts, no filing date — a 90-day lag is assumed); Quality pillar computes F-Score/Z-Score only where fields exist, else N/A with reason |
| News | Finnhub (hourly) | yfinance `get_news` (4-hourly cycle — only ~90 tickers, cheap); GDELT as breadth fallback |
| Analyst data | Finnhub + yfinance | yfinance only; Analysts pillar degrades gracefully |
| Insiders | Finnhub + EDGAR Form 4 | yfinance `insider_transactions` where available; section renders N/A otherwise |

**Currency handling.** Each company stores its reporting currency (USD, EUR, …). Prices, fundamentals, and per-company metrics are always shown in the reporting currency. Portfolio math (returns, covariance, optimization) runs on **local-currency returns**; portfolio-level aggregates (expected return, volatility) are displayed in the user's base currency (default USD) via daily FX rates. FX movements are not modeled, hedged, or attributed in v1 — the portfolio caveats block states this explicitly. The liquidity floor is currency-aware (ADV converted to USD at the daily rate).

## 7. Provider abstraction

All ingestion goes through a `DataProvider` interface with one method per data domain — `get_universe`, `get_prices`, `get_fundamentals`, `get_statements`, `get_analyst_data`, `get_news`, `get_officers`, `get_insider_tx`, `get_calendar`, `get_fx_rates`, `get_bond_yields`, `get_peers` (implementations return `NoDataError` for domains they don't cover, e.g. Finnhub news for European tickers) — with named implementations (`YFinanceProvider`, `FinnhubProvider`, `EdgarProvider`, `FredProvider`, …) and a `ProviderChain` that tries sources in priority order, records per-provider health, and falls back automatically.

Rate limiting (token bucket per provider, sized to each provider's documented limit), exponential backoff, and response caching are built into the chain. **No domain may have a single-source dependency**: every domain in the table above has at least one viable fallback, and the chain's per-provider health is surfaced in `/api/v1/admin/health`.

## 8. Storage

- **PostgreSQL** (primary store): universe, fundamentals snapshots + statements, analyst data, executives, scored news, model outputs, composite scores, refresh audit log.
- **SEC EDGAR `companyfacts`** (per-ticker JSON, fetched on demand at ≤ 10 req/s): the authoritative statement source for US names; it carries filing dates. Two views are stored: `statement` (latest restated values, 5 fiscal years, for scoring and the company page) and `ml_fundamental` (every year, first-reported values with original filing dates, for point-in-time ML training). European names use Yahoo fundamentals-timeseries instead. (The bulk `companyfacts.zip` is a documented scale-up path, not used in v1.)
- **Parquet files / object store** (or Postgres table partitioned by date) for daily price history used in backtests and indicator computation.
- **Redis** (optional, post-v1): hot cache for dashboard queries; v1 serves from Postgres + in-process LRU given the read-heavy, small-dataset profile.
- **Embedding/vector store** (optional, post-v1): for news dedup and retrieval-augmented narrative enhancement.

### Key tables (logical)

```
company(ticker PK, cik, name, exchange, sector, industry, currency, is_sp500, sp500_added, is_nasdaq100, is_eurostoxx50, is_dax, active)
price_daily(ticker, date, open, high, low, close, adj_close, volume)  PK(ticker, date)
fundamentals_snapshot(ticker, as_of, json_payload, source)            PK(ticker, as_of)
statement(ticker, period, period_end, stmt_type, json_payload, source, filed_at)
                                                                      PK(ticker, period, stmt_type, source)
analyst_data(ticker, as_of, consensus, mean_target, low, high, count, distribution_json, source)
news_item(news_id PK, ticker, published_at, title, summary, url, publisher, source, hash UNIQUE(ticker, hash))
news_sentiment(news_id FK, doc_score, doc_label, aspects_json, model_name, model_version, scored_at)
executive(exec_id PK, ticker, name, title, age, since)
insider_tx(tx_id PK, ticker, person, role, tx_type, shares, value, tx_date, source)
earnings_calendar(ticker, earnings_date, eps_estimate, revenue_estimate, hour) PK(ticker, earnings_date)
valuation_graham(ticker, as_of, eps, growth_g, bond_yield_y, intrinsic_v, price, margin_of_safety, source)
                                                                      PK(ticker, as_of)
bond_yield(series, date, value)  PK(series, date)   -- e.g. FRED AAA
model_output(ticker, model_name, model_version, run_at, probability, label, features_json)
ml_training_run(id PK, trained_at, as_of, status, passed_gate, model_name, model_version, mean_auc, rows_train, tickers_scored, reason, report_json)
ml_price_monthly(ticker, month, close, adj_close, high, dividend)     UNIQUE(ticker, month)
split_event(ticker, date, ratio)                                      UNIQUE(ticker, date)
ml_fundamental(ticker, concept, period_end, value, filed_on)          UNIQUE(ticker, concept, period_end)
app_setting(key PK, value JSON)   -- universe scope, ML use-or-skip
fx_rate(pair, date, rate)         UNIQUE(pair, date)
score(ticker, run_id, pillar, raw_value, normalized, weight, rank)    PK(ticker, run_id, pillar)
composite_score(ticker, run_id, score, grade, rank, computed_at)
portfolio(portfolio_id PK, created_at, params_json, universe, solver, status)
portfolio_holding(portfolio_id FK, ticker, weight, shares, sector, composite_score, exp_return, risk_contribution)
portfolio_metrics(portfolio_id PK, exp_return, exp_vol, sharpe, max_drawdown_hist, effective_n, binding_constraints_json, computed_at)
refresh_log(run_id, started_at, finished_at, universe_size, per_pillar_status_json)
provider_health(provider, domain, last_success_at, last_failure_at, consecutive_failures, status)
```

Notes: `cik` on `company` is required for EDGAR joins (ticker↔CIK mapping from `company_tickers.json`). `currency` (reporting currency) drives display conversion and the European paths. `filed_at` on `statement` enables point-in-time feature construction. `source` columns make provenance queryable (which provider supplied each row — needed for the contract tests and the cross-source reconciliation check). Schema changes ship as Alembic migrations with up/down.

## 9. Ingestion pipeline

Scheduled jobs (APScheduler + Postgres-backed job queue; Celery + Redis is the documented scale-up path):

1. **Universe refresh** (weekly): rebuild ticker list from EDGAR files (US) + Euro Stoxx 50 / DAX constituent lists (Europe), mark index membership and reporting currency.
2. **Price sync** (daily post-close): fetch OHLCV for all tickers; upsert; compute derived indicators (SMA50/200, 52w range, 6m/12m momentum, annualized volatility).
3. **Fundamentals sync** (weekdays 23:00, `fundamentals_sync`): quote-level snapshots (Yahoo chart → yfinance chain). **Statements sync** (Mon–Sat 00:00, `statements_sync`): EDGAR `companyfacts` per ticker, Yahoo fundamentals-timeseries for European names and EDGAR gaps; validate schema; flag missing.
4. **News sync** (hourly US / 4-hourly EU): chain Finnhub (when `FINNHUB_API_KEY` is set) → Yahoo search/RSS → yfinance; dedupe by URL/title-hash; enqueue sentiment scoring. Initial backfill: ~1 year of history per US ticker from Finnhub's free tier (90 days is the minimum viable window for sentiment charts).
5. **Sentiment scoring** (hourly at :10; `sentiment_scoring` job): FinBERT document polarity + ABSA (`ABSA_ENABLED`) on unscored items, capped per run.
5a. **Derived fundamentals** (weekdays 23:20; `derived_fundamentals` job): fill valuation ratios from EDGAR statements + latest close and trailing dividends when no provider snapshot exists for the day.
6. **Analyst & executives sync** (daily/weekly): rating distribution from Finnhub, price targets from yfinance (FMP fallback), insider transactions from Finnhub + EDGAR Form 4, officers from yfinance.
6a. **ML scoring** (daily 02:00; `ml_scoring` job): retrain the Random Forest from the stored point-in-time history (`ml_price_monthly`, `split_event`, `ml_fundamental`) and write `model_output` + an `ml_training_run` report. The history itself is downloaded by the refresh pipeline's *history* lane, not by a scheduled job (see [ML pipeline](ml-pipeline.md)).
7. **Scoring run** (daily 02:30, after 2–4; `scoring_run` job): load the latest stored inputs, compute all pillar scores + composite; write `score`, `composite_score` (incl. annualized volatility + dividend yield for the risk-band / yield columns) and `valuation_graham`; publish run. Value multiples fall back to statement-derived P/E, P/S, P/B when no fundamentals snapshot exists.
8. **Narrative generation** (on demand, company page): rule-based narratives always; optional NIM polish only when the feature flag is on. There is no nightly batch in v1.
9. **Canary probes** (every 15 min): one lightweight request per provider per domain; repeated failures open that provider's circuit breaker and alert **before** bulk jobs run against a dead source.

**Idempotency:** every job is upsert-based and safe to re-run; each scoring run gets a `run_id` so the dashboard can pin or compare runs. A run is only "published" when all pillars complete; partial runs are visible only in admin tooling.

**Response validation ("error-as-data" defense).** yfinance can report failure three ways — an exception, an empty result, or the error embedded in the returned data (yfinance #3119). Every ingestion step therefore validates responses, not just absence of exceptions: non-empty result set, schema-conformant fields, and freshness checks against the staleness thresholds. A "successful" call returning an empty frame is recorded as a provider failure and triggers the fallback chain.

## 10. Related documents

- [Architecture](architecture.md) — where these components live in the codebase
- [Ranking methodology](methodology.md) — what the ingested data feeds
- [Operations](operations.md) — env vars, API keys, and job schedules in practice
