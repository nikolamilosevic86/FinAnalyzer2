# FinAnalyzer 2

**Making long-term investing easy — the modern rewrite of [FinAnalyzer](https://github.com/nikolamilosevic86/FinAnalyzer).**

FinAnalyzer 2 is a web application that ranks ~3,100 US and European listed companies by how attractive they are as a **1-year-horizon long-term investment**, explains every score, and builds diversified portfolios with Modern Portfolio Theory.

> ⚠️ **Disclaimer:** FinAnalyzer 2 is an information and research tool. It does not constitute financial advice, and no warranty is given as to accuracy or completeness. Model outputs are probabilistic, may be wrong, and historical performance does not guarantee future results. You are responsible for your own investment decisions.

---

## What it does

- **Ranked dashboard** — a ~590-name **core universe** by default (S&P 500 + Nasdaq-100 + Euro Stoxx 50 + DAX), switchable to the full 10,000+ screened set (Nasdaq/NYSE/AMEX) with one dashboard switch. Each company gets a 0–100 composite score with letter grade, a confidence badge (how many of the six pillars had data), and a ▲/▼ rank change vs. the previous run. Server-side filters (universe, sector, score), CSV export of the current view, and a ★ watchlist persisted in the browser.
- **Company dashboard** — nine sections per design §4.3: price chart with SMA50/200 overlays and a sentiment toggle, fundamentals vs. sector medians (▲/▼/●), Graham intrinsic value with margin of safety and raw inputs, the full six-pillar score breakdown with raw inputs (including per-model SHAP contributions), color-coded news with aspect chips and a click-to-filter sentiment time series, analyst ratings and price targets, executives and six-month insider activity, short-term/long-term analysis tabs, and same-sector peers with a send-to-compare button. Every metric carries a "How to read this" popover.
- **Portfolio Builder** — Markowitz mean-variance optimization over the scored pool: pick N names (5–50), per-name cap (5–25%), sector cap (≤50%), risk aversion, and a currency-aware liquidity floor. Results show the allocation table with per-holding risk contributions, expected return/volatility/Sharpe/effective-N metrics, the efficient frontier (min-vol / max-Sharpe / your-γ markers with top-holdings tooltips), a correlation heatmap, and a rule-based "Why this portfolio" explanation. Save, reload, and export the allocation as CSV.
- **Compare view** — side-by-side fundamentals, pillar scores, and risk for 2–4 tickers: metrics-as-rows with best-in-row chips (direction-aware), a six-pillar radar chart, and group-median deltas. Mixed-currency comparisons suppress the market-cap "best" chip rather than mis-rank without FX.
- **Help & docs** — in-app plain-language documentation for every feature, an onboarding callout, and a "How to read this" affordance on every score, chart, and metric.

## How to use it

1. **Find candidates** — on the Dashboard, filter by universe/sector and sort by score. Click ★ to watchlist names worth researching.
2. **Research a company** — click a row to open its dashboard. Read the score breakdown to see *why* it scores what it does; check the news sentiment and analyst consensus for context; add it to portfolio candidates if it looks interesting.
3. **Compare finalists** — from a company page's peer panel or the Compare tab, put 2–4 names side by side. The radar shows shape-of-quality; the table shows who wins each metric.
4. **Build a portfolio** — the Portfolio tab runs the optimizer over the scored pool. Adjust the parameters (or accept the defaults), press Optimize, and review the allocation, frontier position, and risk decomposition. Export the CSV if you want to take it to your broker.
5. **Interpret everything with care** — every number is a model estimate from historical data. The app explains its own outputs; it never predicts or advises.

## How the ranking works

The composite score aggregates **six pillars**, each explainable down to its raw inputs:

| Pillar | Weight | Method |
|---|---|---|
| ML long-horizon classifier | 25% | Random Forest (modernized from [Milosevic 2016, arXiv:1603.00751](https://arxiv.org/abs/1603.00751)): predicts P(1-year total return ≥ 10%) from the paper's 8 indicators plus value, quality, growth, momentum and risk factors. Trained on monthly point-in-time snapshots since 2010 (first-reported SEC filings, point-in-time S&P 500 membership) with walk-forward validation; see [ML pipeline](docs/ml-pipeline.md) |
| Quality & financial health | 22% | Piotroski F-Score, Altman Z-Score, sector-relative profitability |
| Intrinsic value (Graham) | 16% | Benjamin Graham's revised formula V = [EPS × (8.5 + 2g) × 4.4] / Y with margin of safety — an absolute-valuation anchor |
| Value | 12% | Sector-relative valuation multiples (P/E, P/B, P/S, EV/EBITDA, …) |
| News sentiment | 13% | FinBERT document sentiment + aspect-based sentiment (earnings, litigation, product, …), recency-weighted |
| Analyst consensus | 12% | Rating distribution, price-target upside, revision trend |

Every score is decomposable in the UI ("score breakdown"), models may disagree and the disagreement is shown, and missing data renders as `N/A` with a reason — never a fabricated number. A company with more than three missing pillars gets no composite score at all (the row is greyed out rather than carrying a misleading number).

Narratives are **rule-based by default** (deterministic, testable, no external dependency). An optional free [NVIDIA NIM](https://build.nvidia.com) polish pass is available behind the `NARRATIVE_LLM_ENABLED` flag; it falls back to the rule-based text on any failure and is always labeled "AI-polished (NVIDIA NIM), not financial advice".

## The API

The backend exposes a versioned REST API (OpenAPI docs at `/docs` on the API port). The main endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/ranking` | Ranked list: pagination (≤200/page), universe/sector/score filters, explicit ticker list (powers the watchlist), ETag on the run |
| `GET /api/v1/universe` | The tracked universe with index flags |
| `GET /api/v1/company/{ticker}` | Profile, latest price + 52-week band, fundamentals vs. sector medians |
| `GET /api/v1/company/{ticker}/prices·analysts·intrinsic-value·executives·peers` | Company detail domains (prices bounded 1–365 days) |
| `GET /api/v1/company/{ticker}/score-breakdown·analysis` | Six-pillar breakdown with raw inputs; short/long-term analysis |
| `GET /api/v1/company/{ticker}/news·sentiment-series` | News feed with sentiment; daily sentiment aggregates (window 7/30/90/365) |
| `GET /api/v1/compare?tickers=A,B` | 2–4 ticker comparison with group-median deltas |
| `POST /api/v1/portfolio/optimize` | Run the optimizer and persist the result (validated ranges; actionable 422s) |
| `GET /api/v1/portfolio[·/{id}·/{id}/frontier]` | Saved portfolios, one reloaded identically, its frontier points |
| `GET /healthz` | Liveness (no DB) |
| `POST /admin/refresh`, `GET /admin/health`, `GET /admin/providers`, `POST /admin/providers/{name}/test` | Admin: trigger sync scopes, per-domain freshness, provider status, contract-suite probe — behind the shared `require_admin` dependency (mounted at `/admin`, not `/api/v1/admin`) |

Every non-2xx response is RFC 7807 `application/problem+json` with a stable `type` and a correlation ID safe to quote in bug reports.

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 19 + TypeScript, Vite, **HeroUI v3** (Tailwind v4), TanStack Query/Virtual, Recharts |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.0 + Alembic, Pydantic v2 |
| ML / NLP | scikit-learn (Random Forest), SHAP, transformers (FinBERT), scipy SLSQP |
| Data | PostgreSQL, SEC EDGAR (XBRL bulk), Finnhub, yfinance — **free tiers only** |
| Deployment | **Podman** (rootless containers), `podman-compose` |

Data sources were verified for free-tier stability as of 2026-12-21 — see [Data sources & pipeline](docs/data-sources.md) for the per-domain sourcing strategy, rate-limit math, and known-broken endpoints.

## Repository layout

```
docs/                 Documentation series (start at docs/index.md)
design/               Original monolithic product design document (historical)
.github/              Copilot agent instructions (TDD, security, standards, docs)
backend/              FastAPI application + ingestion/scoring (see docs/architecture.md)
frontend/             React application (see docs/architecture.md)
deploy/               podman-compose stack (postgres 5433, api 8001, frontend 8080)
```

## Getting started

**Prerequisites:** Python 3.12, Node.js 20+, [Podman](https://podman.io) (`brew install podman && podman machine init && podman machine start`).

**One command:**

```bash
cp .env.example .env    # optional — add FINNHUB_API_KEY / FRED_API_KEY
./start.sh              # starts postgres + api + worker + frontend, waits for health,
                        # applies migrations, verifies the API
```

Then open http://localhost:8080 (frontend) or http://localhost:8001/docs (API). `./start.sh --rebuild` rebuilds images after code changes; `./start.sh --down` stops the stack.

### The quick way (Podman, recommended)

```bash
git clone https://github.com/nikolamilosevic86/FinAnalyzer2 && cd FinAnalyzer2
cp .env.example .env                  # fill in provider keys (optional but recommended)
podman-compose -f deploy/podman-compose.yaml up -d
```

Then open **http://localhost:8080** (frontend), **http://localhost:8001/docs** (API docs). Postgres runs on host port **5433**.

The fastest way to fill a fresh install is the **Refresh all data** button on the dashboard (also `POST /api/v1/pipeline/start`; pause/resume/stop via `/api/v1/pipeline/{pause,resume,stop}`): it runs every stage in the background and the ranking fills in as results are published. Otherwise the worker runs the scheduled syncs automatically (scoring at 02:30 after the nightly syncs), or start a scope manually (`universe | prices | fundamentals | news | analysts | statements | derived | sentiment | scoring` — admin routes are mounted at `/admin`, not `/api/v1/admin`). The dashboard stays empty until a scoring run publishes, so on a fresh install run them in order:

```bash
curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=universe"     # S&P 500 flags + listed US + EU names
curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=prices"
curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=statements"   # EDGAR annual statements
curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=derived"      # P/E, P/B, P/S, yield from statements + prices
curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=news"         # Yahoo / Finnhub headlines
curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=sentiment"    # FinBERT scoring (needs the nlp extra)
curl -X POST "http://localhost:8001/api/v1/admin/refresh?scope=scoring"      # publish the ranking
curl "http://localhost:8001/api/v1/admin/health"          # per-domain freshness + provider status
```

After changing frontend/backend code, rebuild the affected image so the stack serves the new bundle (compose does **not** rebuild on `up`):

```bash
podman-compose -f deploy/podman-compose.yaml build frontend api
podman-compose -f deploy/podman-compose.yaml up -d frontend api
```

### Developer workflow

#### Backend

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
make lint        # ruff check
make typecheck   # mypy --strict
make test-cov    # pytest with >= 70% coverage gate
make run         # uvicorn on http://127.0.0.1:8001 (docs at /docs; the vite dev server proxies /api here)

# One-time data backfills (live vendor calls — never in CI):
.venv/bin/python scripts/backfill_prices.py            # full price history
.venv/bin/python scripts/backfill_news.py              # ~1 year of news
.venv/bin/python scripts/smoke_price_sync.py           # 50-ticker smoke
```

#### Frontend

```bash
cd frontend
npm ci           # React 19 + HeroUI v3 + Tailwind v4 (no peer-dep flags needed)
npm run lint     # eslint
npm test         # vitest
npm run coverage # vitest with >= 70% coverage gate
npm run dev      # vite dev server on http://localhost:5173 (proxies /api -> localhost:8001)
```

#### Database migrations

```bash
cd backend
.venv/bin/alembic upgrade head      # apply
.venv/bin/alembic downgrade -1      # revert one
```

### Browser smoke tests (Playwright)

Three coarse browser-level checks run against the live stack (they catch CSS-visibility and wiring bugs that component tests structurally miss):

```bash
cd frontend
npx playwright test                                  # against the vite dev server
SMOKE_BASE_URL=http://localhost:8080 npx playwright test   # against the compose stack
```

CI enforces lint, typecheck, tests, and the ≥ 70% coverage gate on both sides for every PR (see `.github/workflows/ci.yml`).

## Documentation

The documentation is a linked series of topic files — start at **[docs/index.md](docs/index.md)**:

| Document | Covers |
|---|---|
| [User guide](docs/user-guide.md) | How to use every feature of the app |
| [Architecture](docs/architecture.md) | System components, module layout, error contract, tech decisions |
| [Data sources & pipeline](docs/data-sources.md) | Providers, rate limits, contract tests, storage schema, ingestion jobs |
| [Ranking methodology](docs/methodology.md) | The six scoring pillars, composite formula, grades, validation harness |
| [ML & NLP pipeline](docs/ml-pipeline.md) | ML model (data, features, validation, quality gate, results, limitations), sentiment models, narrative engine |
| [API reference](docs/api.md) | REST endpoints, RFC 7807 errors, correlation IDs |
| [Operations](docs/operations.md) | Deployment, configuration, scheduled jobs, admin, troubleshooting |
| [Decisions & risks](docs/decisions.md) | Locked decisions log and risk register |
| [Glossary & references](docs/glossary.md) | Financial/technical terms, academic references, disclaimer |

Historical references: [docs/implementation-plan.md](docs/implementation-plan.md) (the completed P0–P6 implementation plan) and [design/product-design.md](design/product-design.md) (the original monolithic design document).

- **[.github/copilot-instructions.md](.github/copilot-instructions.md)** — the working agreement for AI-assisted development on this repo: mandatory TDD, OWASP-aligned secure coding, per-language standards, and the rule that every change ships both technical and in-app user documentation.

## License

[MIT](LICENSE)
