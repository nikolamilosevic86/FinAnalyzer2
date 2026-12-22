# FinAnalyzer 2

**Making long-term investing easy — the modern rewrite of [FinAnalyzer](https://github.com/nikolamilosevic86/FinAnalyzer).**

FinAnalyzer 2 is a web application that ranks ~3,100 US and European listed companies by how attractive they are as a **1-year-horizon long-term investment**, explains every score, and builds diversified portfolios with Modern Portfolio Theory.

> ⚠️ **Disclaimer:** FinAnalyzer 2 is an information and research tool. It does not constitute financial advice, and no warranty is given as to accuracy or completeness. Model outputs are probabilistic, may be wrong, and historical performance does not guarantee future results. You are responsible for your own investment decisions.

---

## What it does

- **Ranked dashboard** — S&P 500 by default, expandable to ~3,000 US names (Nasdaq/NYSE/AMEX screen) plus European large caps (Euro Stoxx 50 + DAX). Each company gets a 0–100 composite score with letter grade, risk band, and dividend yield.
- **Company dashboard** — fundamentals vs. sector medians, price chart with sentiment overlay, color-coded news with aspect-based sentiment, sentiment time series, analyst ratings and price targets, executives and insider activity, peers, and a written short-term/long-term analysis.
- **Portfolio Builder** — Markowitz mean-variance optimization (Ledoit–Wolf covariance, weight/sector constraints) with an efficient frontier, per-holding risk contributions, and a plain-language explanation of the result.
- **Compare view** — side-by-side fundamentals, pillar scores, and risk for 2–4 tickers.

## How the ranking works

The composite score aggregates **six pillars**, each explainable down to its raw inputs:

| Pillar | Weight | Method |
|---|---|---|
| ML long-horizon classifier | 25% | Random Forest (modernized from [Milosevic 2016, arXiv:1603.00751](https://arxiv.org/abs/1603.00751)): predicts P(price ≥ +10% in 1y) from the paper's 8 indicators plus sector-relative valuation, quality, growth, momentum, and risk features |
| Quality & financial health | 22% | Piotroski F-Score, Altman Z-Score, sector-relative profitability |
| Intrinsic value (Graham) | 16% | Benjamin Graham's revised formula V = [EPS × (8.5 + 2g) × 4.4] / Y with margin of safety — an absolute-valuation anchor |
| Value | 12% | Sector-relative valuation multiples (P/E, P/B, P/S, EV/EBITDA, …) |
| News sentiment | 13% | FinBERT document sentiment + aspect-based sentiment (earnings, litigation, product, …), recency-weighted |
| Analyst consensus | 12% | Rating distribution, price-target upside, revision trend |

Every score is decomposable in the UI ("score breakdown"), models may disagree and the disagreement is shown, and missing data renders as `N/A` with a reason — never a fabricated number.

Narratives are **rule-based by default** (deterministic, testable, no external dependency). An optional free [NVIDIA NIM](https://build.nvidia.com) polish pass is available behind a feature flag.

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 18 + TypeScript, Vite, **HeroUI**, TanStack Query/Virtual, Recharts |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.0 + Alembic, Pydantic v2 |
| ML / NLP | scikit-learn, LightGBM, SHAP, transformers (FinBERT), cvxpy |
| Data | PostgreSQL, SEC EDGAR (XBRL bulk), Finnhub, yfinance — **free tiers only** |
| Deployment | **Podman** (rootless containers), `podman-compose` |

Data sources were verified for free-tier stability as of 2026-12-21 — see the [design document](design/product-design.md) §5.1 for the per-domain sourcing strategy, rate-limit math, and known-broken endpoints.

## Repository layout

```
design/               Product design document (source of truth)
docs/                 Implementation plan (trackable tasks)
.github/              Copilot agent instructions (TDD, security, standards, docs)
backend/              FastAPI application + ingestion/scoring (see design §7.2)
frontend/             React application (app shell lands in P2.12)
deploy/               podman-compose stack (postgres 5433, api 8001, frontend 8080)
```

## Getting started

> Implementation is in progress — P0 (foundations) and P1 (data plane) are complete; scoring and UI follow the plan in [docs/implementation-plan.md](docs/implementation-plan.md). The steps below describe the developer workflow.

**Prerequisites:** Python 3.12, Node.js 20+, [Podman](https://podman.io) (`brew install podman && podman machine init && podman machine start`).

### Backend

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
make lint        # ruff check
make typecheck   # mypy --strict
make test-cov    # pytest with >= 70% coverage gate
make run         # uvicorn on http://127.0.0.1:8000 (docs at /docs)

# One-time data backfills (live vendor calls — never in CI):
.venv/bin/python scripts/backfill_prices.py            # full price history
.venv/bin/python scripts/backfill_news.py              # ~1 year of news
.venv/bin/python scripts/smoke_price_sync.py           # 50-ticker smoke
```

### Frontend

```bash
cd frontend
npm install
npm run lint     # eslint
npm test         # vitest
npm run coverage # vitest with >= 70% coverage gate
npm run dev      # vite dev server on http://localhost:5173
```

### Full stack (Podman)

```bash
podman-compose -f deploy/podman-compose.yaml up -d   # api, worker, postgres, frontend
```

Host ports avoid common conflicts: postgres **5433**, api **8001**, frontend **8080**. The `worker` service runs the APScheduler job registry (`python -m app.worker`) — nightly syncs, hourly US / 4-hourly EU news, and 15-minute canary probes.

After changing frontend/backend code, rebuild the affected image so the stack serves the new bundle:

```bash
podman-compose -f deploy/podman-compose.yaml build frontend && \
podman-compose -f deploy/podman-compose.yaml up -d frontend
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

- **[docs/implementation-plan.md](docs/implementation-plan.md)** — the trackable implementation plan: phased tasks with acceptance criteria, TDD requirements, and checkboxes for progress tracking.
- **[design/product-design.md](design/product-design.md)** — the complete product design: goals, UX specification, data architecture, ranking methodology, system architecture, ML/NLP detail, milestones, risks, and the decisions log.
- **[.github/copilot-instructions.md](.github/copilot-instructions.md)** — the working agreement for AI-assisted development on this repo: mandatory TDD, OWASP-aligned secure coding, per-language standards, and the rule that every change ships both technical and in-app user documentation.

## License

[MIT](LICENSE)
