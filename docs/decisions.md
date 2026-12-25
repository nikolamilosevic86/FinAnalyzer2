# Decisions & Risks

← [Documentation index](index.md) · Related: [Architecture](architecture.md) · [Methodology](methodology.md)

## 1. Decisions log

All previously open questions were decided on 2026-12-21. Recorded so implementation has no ambiguity:

| # | Decision | Choice | Consequence |
|---|----------|--------|-------------|
| 1 | Paid data provider | **Free tier only** | 4 h refresh budget; FMP documented as future upgrade path only |
| 2 | LLM for narratives | **Rule-based by default; optional free NVIDIA NIM** (build.nvidia.com) behind a feature flag | Deterministic template engine is the primary path; NIM is polish-only, rate-limited, fallback-safe |
| 3 | Auth | **None in v1** | Localhost binding, auth-ready `/api/v1/admin` dependency, no user accounts |
| 4 | Universe | **Nasdaq + NYSE + AMEX screen + Euro Stoxx 50 + DAX** (US + European large caps, ~3,100 names) | Per-domain European sourcing paths, reporting-currency column, FX display conversion, currency-aware liquidity floor; FX trading still out of scope |
| 5 | News history depth | **1 year backfill** (90 days is the minimum viable window) | One-time Finnhub backfill for US names; GDELT remains the longer-history fallback |
| 6 | Backtest UI | **CLI only** (permanent for v1) | Validation harness stays a script |
| 7 | Risk-profile calibration | **Keep reasonable defaults** (γ = 8/4/2/1, target vols 10/15/20%) | Recalibration possible later via the backtest harness |
| 8 | Deployment | **Podman** (rootless, daemonless), installed as part of setup | `podman-compose` runs the full stack |

### 1.1 Later decisions

| # | Decision | Choice | Why / alternatives considered |
|---|----------|--------|-------------------------------|
| 10 | Scoring-run job & ingestion fixes | **`scoring_run` job** (`app/scoring/job.py` + pure `app/scoring/pipeline.py`) scheduled 02:30 after the nightly syncs and triggerable via `/api/v1/admin/refresh?scope=scoring`; risk metrics (`annualized_vol`, `dividend_yield`) frozen on `composite_score`; universe = EDGAR `company_tickers_exchange.json` screened to listed exchanges + Wikipedia S&P 500 list for the `is_sp500` flag; EDGAR statements aggregated into annual rows; `yahoo_chart` price fallback | Nothing ever published a run, so the dashboard was always empty; every EDGAR ticker (incl. OTC) was flagged S&P 500; the EDGAR statement rows failed validation; one yfinance 429 crashed whole jobs. Alternatives: computing pillars inside `run_scoring` (rejected — keeps the runner a pure publisher); paid data provider (rejected by decision 1); value multiples only from yfinance (rejected — statement-derived P/E, P/S, P/B keep the Value pillar alive during Yahoo quote outages) |
| 11 | Free fallbacks for news, valuation ratios & sentiment | **`yahoo_news` provider** (Yahoo search API → headline RSS) in the news chain after Finnhub and before yfinance; **`derived_fundamentals` job** (23:20) computing P/E, P/B, P/S, market cap, EPS TTM, book value and dividend yield from EDGAR statements + Yahoo chart prices/dividends into `fundamentals_snapshot` (`source="derived"`, never overwriting a provider snapshot); **`sentiment_scoring` job** (hourly :10) running FinBERT (+ ABSA, `ABSA_ENABLED`) on unscored news; torch/transformers as an optional `nlp` extra; `GET /company/{ticker}/financials` for multi-year statement history; company page deep link `?company=TICKER` | Without a Finnhub key and with Yahoo quote/crumb endpoints returning 401/429, the Sentiment and Value pillars and the company page stayed empty. Alternatives: GDELT / Google News RSS (rejected for now — no ticker tagging, noisier matches); paid feeds (decision 1); torch as a hard dependency (rejected — ~1 GB, the API image doesn't need it; `INSTALL_NLP=true` build arg bundles it for the worker) |
| 12 | One-click background refresh pipeline | **`/api/v1/pipeline` (start/pause/resume/stop/status)** backed by an in-process `PipelineController` and a staged runner (universe if empty → prices → statements → derived ratios → provisional scoring → news → sentiment → final scoring), batches of 25 tickers with a pause/stop checkpoint between batches; the dashboard polls status and refetches the ranking whenever `published_runs` changes | Cold install needed a sequence of curl commands and the dashboard stayed empty until the end. Provisional scoring after the ratios stage makes rows appear minutes into the run instead of at the end. Alternatives: reuse `/admin/refresh` scopes (rejected — fire-and-forget, no pause/stop/progress); a task queue such as Celery/RQ (rejected — new infrastructure for a single-user app); WebSockets/SSE (rejected — 2 s polling is simpler and enough). Limits: state lives in the API process (lost on restart, one API replica); a stop/pause takes effect after the current batch; an interim ranking is provisional |
| 13 | Concurrent streaming pipeline, Yahoo statements for Europe, progressive ranking | Pipeline lanes (prices, statements, derived ratios, news, sentiment) run concurrently; each lane downloads a batch of 25 tickers with bounded concurrency + exponential-backoff retries (`app/sync/prefetch.py`), stores it in one short transaction and reports progress, so data lands as it is downloaded; transient failures are retried once at the end of the lane. New `YahooStatementsProvider` (fundamentals-timeseries endpoint) covers Euro Stoxx/DAX names and is the fallback for US names EDGAR lacks. `NoDataError` no longer opens a provider's circuit breaker. Prices: Yahoo chart first, yfinance fallback. `GET /api/v1/ranking?include_unscored=true` lists priced-but-unscored companies after the scored rows, with `price` and `change_1d` on every row, so the dashboard fills while scoring catches up | ~50% of European statements failed (yfinance has no statements; a 'no coverage' answer tripped the breaker), everything ran sequentially at ~1.5 calls/s, and prices were invisible until the first scoring run. Probed Yahoo chart/search/timeseries with 60+ concurrent calls: all HTTP 200. Alternatives: raising only rate limits (rejected — latency, not rate, dominated); a worker pool with a DB write per ticker (rejected — many tiny transactions); WebSocket push for new rows (rejected — 2 s polling suffices). Prices are backfilled with up to 10 years of daily history on the first run (companies whose oldest stored bar is under ~5.5 years old get `period=10y`, others only the 1-year daily update); indicators (52-week range, SMA, momentum, volatility) still use only the trailing year, and the company price chart offers 5Y/10Y. Limits: Yahoo endpoints are unofficial and may throttle; US-listed foreign filers rely on the Yahoo fallback |
| 9 | Frontend UI stack | **HeroUI v3 on React 19 + Tailwind v4**; full UI rewrite using HeroUI components, shared `components/ui/` primitives, and theme-aware Recharts (CSS-variable palette, shared tooltip) with light/dark toggle | HeroUI was mandated but the scaffold never actually used it. v3 is the current release, needs React 19 and Tailwind v4, and removes the `--legacy-peer-deps` workaround. Alternatives: staying on HeroUI v2 / React 18 (deprecated line, kept the peer-dep hack); another component library (conflicts with the mandated design system); a second chart library (rejected — Recharts stays the single chart library) |

## 2. Risks & mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Yahoo Finance endpoints break/change (known issue from the original tool; yfinance currently has broken analyst and quarterly-financials endpoints) | Data outage | ProviderChain with multiple providers; nightly contract tests; response validation against error-as-data; cached last-good data with staleness flags |
| Rate limiting at free data sources | Slow/incomplete refresh | Token-bucket limiter sized to documented limits; chunked schedules; incremental syncs; EDGAR bulk downloads instead of per-ticker calls; optional paid provider keys |
| Free-tier licensing drift (Finnhub/yfinance terms change) | Forced re-architecture | Provider abstraction isolates vendors behind one interface; licensing tracked; paid FMP tier is a drop-in replacement |
| Survivorship/look-ahead bias in ML training | Overstated model quality | Point-in-time feature discipline, walk-forward CV, honest validation harness, documented limitations |
| Sentiment models misread financial text | Wrong pillar signal | Financial-domain model (FinBERT), aspect-level review, neutral band, low-coverage flag instead of fabricated scores |
| Narrative overreach (rule-based text reads more confident than the data warrants) | Misleading content | Templates use hedged phrasing ("model estimates", "historically"); numbers injected only from the grounding payload; golden-file tests pin template output; visible "not financial advice" tag; optional NIM polish validated against the same payload before display |
| Correlated pillars over-concentrate the ranking | Misleading composite | Backtest harness with IC/decile analysis; weight presets; pillar decomposition shown so users can discount |
| ~3,100-ticker UI performance | Janky table | Virtualization, server-side pagination/filtering, ETag caching |
| Free analyst data coverage gaps | Missing pillar | Re-normalization over available pillars; breadth flags; graceful degradation of the Analysts pillar; optional paid provider |
| Cross-source data conflicts (e.g., yfinance vs EDGAR fundamentals disagree) | Inconsistent scores shown to user | Single canonical source per domain; provenance stored per row; reconciliation check in scoring run flags >5% divergence between sources for the same metric |
| MPT optimizer instability (noisy μ/Σ → extreme or meaningless weights) | Portfolio looks precise but is estimation-error-driven | Ledoit–Wolf shrinkage; weight caps + sector caps; N ≤ 50; score-implied return blending; mandatory caveats block and risk-contribution disclosure |
| Users over-trust scores (automation bias) | Decisions anchored on a single number | Confidence badges (pillar coverage), "how to read" help everywhere, model disagreement shown, mandatory caveats, risk band on the first screen |

## 3. Non-goals (v1)

- Intraday/real-time trading signals, order execution, brokerage integration, or automated rebalancing. (Portfolio *construction* via Modern Portfolio Theory is in scope, but the app never places trades.)
- Options, fixed income, or crypto. (FX *conversion for display* is in scope for European names; FX trading is not.)
- Backtesting UI — the backtest harness is CLI-only, permanently for v1.
- Multi-user accounts, entitlements, authentication, or payment — single-user, localhost-bound deployment in v1.
- Hosted LLM services (OpenAI/Azure/Anthropic) — narratives are rule-based by default; the only optional LLM is a free NVIDIA NIM endpoint.
- Tax or regulatory reporting.

## 4. Related documents

- [Architecture](architecture.md) — the system these decisions shaped
- [Data sources](data-sources.md) — provider constraints behind decisions 1 and 4
- [ML & NLP pipeline](ml-pipeline.md) — the narrative engine behind decision 2
