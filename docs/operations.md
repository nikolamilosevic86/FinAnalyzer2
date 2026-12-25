# Operations Guide

← [Documentation index](index.md) · Related: [Architecture](architecture.md) · [Data sources](data-sources.md)

How to run, configure, and operate FinAnalyzer 2.

## 1. Prerequisites

- **Podman** (rootless, daemonless — preferred over Docker) with `podman-compose`.
- API keys (all optional but recommended):
  - `FINNHUB_API_KEY` — free from [finnhub.io](https://finnhub.io); unlocks US news, analyst recommendations, insiders, earnings calendar, peers.
  - `FRED_API_KEY` — free from [fred.stlouisfed.org](https://fred.stlouisfed.org); required for the Graham intrinsic-value pillar (AAA bond yield).
  - `NIM_API_KEY` — free from [build.nvidia.com](https://build.nvidia.com); only needed if you enable LLM narrative polish (off by default).

## 2. Quick start

**One command:**

```bash
cp .env.example .env    # optional — add your API keys
./start.sh
```

`start.sh` starts the whole stack (postgres, api, worker, frontend), waits for each service to become healthy, and verifies that the API and frontend respond. The api container runs `alembic upgrade head` before serving, so a fresh clone gets its schema without a local venv; when `backend/.venv` exists, `start.sh` also applies migrations from the host. All ports are published on **127.0.0.1 only**: v1 has no auth, and the Postgres credentials are well known. Flags:

| Command | Effect |
|---|---|
| `./start.sh` | Start the stack (no-op for already-running services) |
| `./start.sh --rebuild` | Rebuild images first — use after code changes (podman-compose does **not** recreate running containers on rebuild) |
| `./start.sh --down` | Stop the stack |

Manual equivalent, if you prefer running the steps yourself:

```bash
# 1. Configure
cp .env.example .env
# edit .env — add your API keys

# 2. Run the stack
podman-compose -f deploy/podman-compose.yaml up -d

# 3. Open
#    Frontend:  http://localhost:8080
#    API:       http://localhost:8001  (docs at /docs)
#    Postgres:  localhost:5433
```

> **Note:** `podman-compose up` does **not** recreate already-running containers after an image rebuild. After changing code, `podman-compose down` (or stop/rm the containers) then `up -d` again.

## 3. Configuration (env vars)

All configuration is via environment variables / `.env` (gitignored). See `.env.example` for the full annotated list. Key variables:

| Variable | Purpose | Default |
|---|---|---|
| `DATABASE_URL` | Postgres connection string | compose-provided |
| `FINNHUB_API_KEY` | Finnhub free-tier access | unset (US news/analysts degraded) |
| `FRED_API_KEY` | FRED AAA bond yield (Graham pillar) | unset (Graham pillar N/A) |
| `NARRATIVE_LLM_ENABLED` | Enable optional NVIDIA NIM narrative polish | `false` |
| `NIM_API_KEY` | NVIDIA NIM key (only when the flag is on) | unset |
| `CORS_ORIGINS` | Allowed frontend origin | frontend compose URL |

Secrets only via env — never hardcoded, never logged.

## 4. Scheduled jobs

The `worker` service (`python -m app.worker`) runs these jobs with APScheduler. The registry is in `app/core/scheduler.py`, and every run is audited in `refresh_log`. Times are cron expressions in the worker's local timezone (UTC in the container). Every job covers the selected analysis scope (core by default).

| Job | Cron | What it does |
|---|---|---|
| `universe_refresh` | Mon 06:00 | Rebuild the ticker list from EDGAR + index constituents (S&P 500 with entry dates, Nasdaq-100, Euro Stoxx 50, DAX) |
| `price_sync` | Mon–Fri 22:30 | Daily OHLCV + derived indicators |
| `fx_sync` | Mon–Fri 22:45 | EURUSD, GBPUSD, CHFUSD, SEKUSD daily rates (portfolio base-currency conversion) |
| `fundamentals_sync` | Mon–Fri 23:00 | Quote-level fundamentals snapshots |
| `analyst_sync` | Mon–Fri 23:15 | Analyst consensus, distribution and price targets |
| `derived_fundamentals` | Mon–Fri 23:20 | P/E, P/B, P/S, market cap, EPS TTM, book value, dividend yield from statements + prices/dividends (`source="derived"`; never overwrites a provider snapshot) |
| `calendar_sync` | Mon–Fri 23:30 | Earnings calendar |
| `statements_sync` | Mon–Sat 00:00 | Annual statements (EDGAR for US, Yahoo fundamentals-timeseries for Europe and EDGAR gaps) |
| `ml_scoring` | Daily 02:00 | Retrain the ML model from the stored point-in-time history and write `model_output` (see [ML pipeline](ml-pipeline.md)) |
| `scoring_run` | Daily 02:30 | All six pillars + composite, risk metrics and Graham valuations; publish the run (`app/scoring/job.py`) |
| `news_sync_us` | Hourly at :00 | US headlines (Finnhub → Yahoo → yfinance), dedup |
| `news_sync_eu` | Every 4 h at :00 | European headlines |
| `sentiment_scoring` | Hourly at :10 | FinBERT (+ ABSA when `ABSA_ENABLED`) on unscored news, ≤ 500 items/run; needs the `nlp` extra (`pip install -e ".[nlp]"`, or build the image with `--build-arg INSTALL_NLP=true`) |
| `bond_yield_sync` | Fri 07:00 | FRED AAA corporate yield for the Graham pillar (needs `FRED_API_KEY`) |
| `canary_probe` | Every 15 min | One contract check per provider/domain (yfinance prices, Finnhub news when keyed); results go to `provider_health` (`healthy`, `degraded`, `open` after 3 failures in a row) and `/admin/health` |

Narratives are not a scheduled job: the company page builds them on demand from stored data, and the optional NIM polish is applied only when `NARRATIVE_LLM_ENABLED` is on.

All jobs are idempotent (upsert-based) and safe to re-run. Full job descriptions: [Data sources §9](data-sources.md#9-ingestion-pipeline).

## 5. Admin endpoints

`/admin/*` routes are guarded by a shared dependency (no-op in v1 — the app is single-user and localhost-bound; an auth token can be added later without touching handlers):

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/admin/refresh?scope=universe\|prices\|fundamentals\|news\|analysts\|statements\|scoring\|derived\|sentiment` | Start the scope's job in the background (202, 409 while the same job runs; audited in `refresh_log`) |
| `GET /api/v1/admin/health` | Per-domain freshness + provider status from the canary probes (`provider_health`) |
| `GET /api/v1/admin/providers` | Providers, claimed domains and persisted status |
| `POST /api/v1/admin/providers/{name}/test` | Run the contract test for one provider |

### ML model (dashboard "Initialize ML model")

The ML panel under the refresh controls runs `POST /api/v1/ml/initialize`. The run:

- fetches what the model trains on: prices, statements, valuation ratios, and the **ML training history** (monthly prices since listing, split events and first-reported SEC facts for every ticker; about 3 minutes for the core universe);
- trains a Random Forest on monthly point-in-time snapshots with walk-forward validation and a 12-month embargo;
- stores the report and publishes a ranking.

The panel shows the three quality-gate checks (mean AUC ≥ 0.53, better than a coin flip in ≥ 70% of test years, top-vs-bottom decile spread > 0), the per-year AUC and spread, and the most influential features. The user decides: **use it** (default on), **skip it** (the ML pillar shows N/A), or — only when the model is below the gate — **use it anyway**. A nightly `ml_scoring` job (02:00) retrains from the stored history with the same rules. **Refresh all data** only downloads history for tickers whose history is missing or older than last month. Runs are mutually exclusive with the full refresh. Migration `f9c3e1a7b2d5` adds `ml_training_run` and `app_setting`. Migration `b7e2c9d4a1f3` adds `ml_price_monthly`, `split_event`, `ml_fundamental` and `company.sp500_added`. After upgrading, run **Initialize ML model** once. It re-reads the S&P 500 list (for the entry dates), downloads the history and replaces the old year-end model (features-v1). See [ML pipeline](ml-pipeline.md) for the method.

### Analysis universe (core vs full)

By default every refresh, scoring run, ML training and scheduled sync covers the **core universe**: S&P 500 + Nasdaq-100 + Euro Stoxx 50 + DAX (~590 names). The dashboard switch **Analyse the full universe** (`PUT /api/v1/universe/scope {"scope": "full"}`) widens that to every active company in the EDGAR screen (10,000+; the first refresh then takes hours and most small caps have thin data). The switch is refused with 409 while a refresh or ML run is active. Index membership is re-read by the weekly universe job; run it once after upgrading (migration `a1d4b8c2e6f7` adds `company.is_nasdaq100`, default false) or let **Refresh all data** seed it.

### Refresh pipeline (dashboard button)

`POST /api/v1/pipeline/start` (the dashboard's **Refresh all data** button) runs for the selected universe (core by default) in the API process: universe (only if empty), then **concurrent lanes** — prices (10-year daily history backfilled on the first run, 1-year update afterwards), statements (EDGAR → Yahoo fallback for US, Yahoo for Europe), valuation ratios (per batch, enriched from the Yahoo quote, with interim scoring runs), analyst ratings (Yahoo quoteSummary), news and sentiment — then the ML model (skipped with a reason when it fails its quality gate) and a final ranking. Each lane downloads batches of 25 tickers with bounded concurrency and exponential-backoff retries, stores each batch immediately, and retries transient failures once at the end, so the dashboard fills as data is downloaded (prices first, scores as they are computed). Pause/stop act after the current batch. State is in memory (a restart resets it) and only one run is active at a time. Sentiment needs the optional `nlp` extra; without it that stage is skipped with a visible message. In a container behind a TLS-inspecting proxy the container needs the corporate CA (see below), otherwise provider calls fail per ticker and are counted as failed.

## 6. Freshness & staleness

Per-domain staleness thresholds (flagged amber at 1×, red at 2×):

| Domain | Threshold |
|---|---|
| Prices | > 1 trading day |
| News | > 24 h |
| Analyst data | > 7 days |
| Fundamentals | > 7 days |
| Statements | > 100 days (quarterly cycle) |

The dashboard shows a freshness banner with per-domain "as of" dates; every data panel shows its own "as of" date.

## 7. Database migrations

Schema changes ship as Alembic migrations (each with up/down and a comment). The api container applies them automatically on start; locally:

```bash
cd backend
.venv/bin/alembic upgrade head      # apply
.venv/bin/alembic downgrade -1      # roll back one
```

## 8. Development workflow

```bash
# Backend (from backend/)
.venv/bin/pytest                    # full suite (unit + api + golden)
.venv/bin/pytest tests/unit -x      # fast subset
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy app

# Frontend (from frontend/)
npm ci
npm test
npm run lint && npx tsc -b

# Playwright smoke (frontend e2e)
npx playwright test
```

CI runs all of this on every push: backend (ruff, mypy strict, pytest with ≥ 70% coverage, Postgres service) and frontend (eslint, tsc, vitest with coverage).

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Ranking rows show `N/A` scores | Scoring run hasn't published yet, or > 3 pillars missing | Check `GET /api/v1/admin/health`; trigger `POST /api/v1/admin/refresh?scope=scoring` (or the dashboard's Refresh analysis button) |
| Graham intrinsic value N/A | `FRED_API_KEY` missing | Add the key, restart the api + worker containers |
| No news for European tickers | Expected without Finnhub (EU routes via yfinance) | Verify worker logs; news sync for EU runs 4-hourly |
| Provider outage banner | Circuit breaker open after repeated failures | Check `GET /api/v1/admin/providers`; the chain falls back automatically; `[Retry]` re-fetches |
| Containers running old code after rebuild | `podman-compose up` doesn't recreate | `./start.sh --rebuild` (or `podman-compose down && podman-compose -f deploy/podman-compose.yaml up -d`) |

## 10. Related documents

- [Architecture](architecture.md) — what each container runs
- [Data sources](data-sources.md) — provider limits, licensing, job details
- [API reference](api.md) — endpoint details

### Corporate TLS-inspecting proxies

Behind a TLS-inspecting proxy (e.g. Netskope/Zscaler) provider calls fail with `CERTIFICATE_VERIFY_FAILED`. Point Python at a CA bundle that includes the proxy root (never disable verification):

```bash
cat "$(backend/.venv/bin/python -c 'import certifi; print(certifi.where())')" /path/to/proxy-root-ca.pem > ~/ca-bundle.pem
export SSL_CERT_FILE=~/ca-bundle.pem REQUESTS_CA_BUNDLE=~/ca-bundle.pem CURL_CA_BUNDLE=~/ca-bundle.pem
```
