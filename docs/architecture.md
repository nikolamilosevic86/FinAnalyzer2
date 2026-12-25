# Architecture

← [Documentation index](index.md)

FinAnalyzer 2 is a two-tier web application: a **React SPA** talking JSON over HTTPS to a **Python FastAPI backend**, backed by **PostgreSQL**, with scheduled ingestion jobs running inside the backend process (APScheduler). Deployment is **Podman** containers via `podman-compose`.

## 1. High-level view

```
┌─────────────────────┐        ┌──────────────────────────────────────────────┐
│  React SPA (Vite)   │  HTTPS │              Python Backend (FastAPI)        │
│  TanStack Query     ├────────┤  ┌────────────┐   ┌──────────────────────┐    │
│  Recharts           │  JSON  │  │ REST API   │──▶│ Service layer        │    │
│                     │        │  │ /api/v1/*  │   │ (ranking, company,   │    │
└─────────────────────┘        │  └────────────┘   │  news, narrative)    │    │
                               │  ┌────────────┐   └──────────┬───────────┤
        Scheduled jobs ───────▶│  │ Ingestion  │◀──┐           ▼           │
                               │  │ workers    │   │   ┌──────────────────┐│
                               │  └─────┬──────┘   │   │ Scoring engine   ││
                               │        ▼          │   │ pillars + agg    ││
                               │  ┌──────────────────────┐ └────────┬───────┤
                               │  │ ProviderChain        │          ▼       │
                               │  │ yfinance│Finnhub│    │   ┌──────────────┐
                               │  │ EDGAR│FRED          │   │ PostgreSQL   │
                               │  └──────────────────────┘   └──────────────┘
                               │  ┌──────────────────────┐
                               │  │ NLP service          │
                               │  │ FinBERT + ABSA +     │
                               │  │ rule-based narrative │
                               │  └──────────────────────┘
                               └──────────────────────────────────────────────┘
```

Key properties:

- **Provider abstraction** — no domain has a single-source dependency; see [Data sources](data-sources.md#7-provider-abstraction).
- **Batch, not real-time** — ML inference and scoring run as scheduled batch jobs; the API serves stored results.
- **Fail closed** — missing data renders as `N/A — reason`, never a fabricated zero; see [Error handling](#4-error-contract-rfc-7807).

## 2. Backend (Python 3.12, FastAPI)

### 2.1 Module layout

```
backend/
  app/
    api/            # routers: ranking, company (+detail/analysis), sentiment (news),
                    #           compare, portfolio, admin
    portfolio/      # MPT optimizer (scipy SLSQP), Ledoit-Wolf covariance, frontier,
                    #           risk decomposition
    scoring/        # pillar implementations, normalization, aggregation, runner,
                    #           backtest harness
    ml/             # feature builder, training pipeline, inference, SHAP, model
                    #           registry, drift monitoring
    nlp/            # sentiment (FinBERT), ABSA, aggregation, narrative engine,
                    #           NIM polish, scoring worker
    ingestion/      # provider interface + implementations (yfinance, Finnhub, EDGAR,
                    #           FRED), provider chain, rate limiter, contract tests
    sync/           # per-domain sync jobs (prices, fundamentals, statements, news,
                    #           analysts, ...)
    seeds/          # universe seed (EDGAR + index constituents)
    db/             # SQLAlchemy models, migrations (Alembic)
    core/           # config (pydantic-settings), logging, errors (RFC 7807), scheduler
  tests/            # unit + api (pytest), golden-file tests for scoring
  scripts/          # backfill, backtest CLI, seed universe
```

### 2.2 Key technology decisions

| Concern | Choice | Rationale |
|---|---|---|
| API framework | **FastAPI + Pydantic v2** | Typed request/response schemas; OpenAPI docs for free |
| Persistence | **SQLAlchemy 2.0 + Alembic** on PostgreSQL | JSONB for flexible provider payloads with typed extraction at the service layer |
| Job scheduling | **APScheduler + Postgres-backed job queue** | The ~4 h free-tier refresh budget does not need a distributed worker pool; removes two services from deployment. **Celery + Redis** is the documented scale-up path — the job interface is identical, so the swap is contained to `core/scheduler` |
| ML | **scikit-learn** (Random Forest), **shap** (explanations) | Each training attempt is stored in `ml_training_run` (validation report) and its predictions in `model_output` with model and feature-set version; the model is retrained nightly from stored point-in-time history rather than persisted as a file (mlflow is unnecessary overhead at this scale). A gradient-boosted challenger was evaluated and not adopted (decision 18) |
| Portfolio optimizer | **scipy SLSQP** + **sklearn LedoitWolf** | Direct QP solve with analytic gradients at N ≤ 50; no extra dependency (cvxpy not needed) |
| Sentiment | **Transformers** (`ProsusAI/finbert`); ABSA via zero-shot NLI | Interface-based so implementations can swap |
| Narratives | **Rule-based template engine** (`nlp/narrative.py`); optional **NVIDIA NIM** polish behind `NARRATIVE_LLM_ENABLED` (default off, key via `NIM_API_KEY`) | Deterministic, golden-file tested, zero external dependency; NIM is polish-only with strict grounding and automatic fallback. No OpenAI/Azure/Anthropic dependency anywhere |
| Errors | **RFC 7807 `problem+json`** via FastAPI exception handlers | User-safe `detail`, machine-readable `type`, no internals leaked; `X-Correlation-ID` middleware ties every response to its structured log line |

## 3. Frontend (React 19 + TypeScript, Vite)

### 3.1 Module layout

```
frontend/
  src/
    api/            # typed client generated from OpenAPI (orval/openapi-typescript)
    pages/          # DashboardPage, CompanyPage, PortfolioBuilderPage, ComparePage
    components/     # RankingTable, PillarBar, ScoreBadge, PriceChart,
                    # NewsFeedItem, SentimentTimeChart, AnalystPanel,
                    # ExecutivesPanel, ScoreBreakdown, AnalysisTabs, ModelVotes,
                    # CompareTable, PeerPanel, ConfidenceBadge, RiskBandChip,
                    # HowToRead (shared help popover),
                    # charts/: ChartCard, ChartSkeleton, ChartErrorBoundary,
                    #   DataTableFallback (shared chart kit)
                    # errors/: ErrorState, PanelErrorCard, ToastProvider
                    # PortfolioWizard, AllocationTable, FrontierChart,
                    # RiskContributionChart, CorrelationHeatmap, SectorDonut
    hooks/          # useRanking, useCompany, useNews, usePortfolio, useCompare
                    # (TanStack Query)
    stores/         # filters (zustand), watchlist, portfolio params
                    # ui/: SectionCard, StatTile, PageHeader, Segmented,
                    #   ToggleSwitch, ThemeToggle, EmptyState, InlineError,
                    #   ScoreRing (shared HeroUI-based primitives)
    index.css       # Tailwind v4 + @heroui/styles import, theme tokens
                    # (light/dark), chart palette CSS variables
```

### 3.2 Frontend stack decisions

- **HeroUI v3** (formerly NextUI) is the mandated component system on its **Tailwind v4** foundation (`@heroui/styles` + `@tailwindcss/vite`; no provider component) — all UI built from HeroUI components and theme tokens; custom visuals (charts, heatmaps) are wrapped in HeroUI `Card`. Light/dark theme is toggled in the navbar and persisted in `localStorage` (`heroui-theme`); an inline script in `index.html` applies it before first paint.
- Chart colors come from CSS variables (`--chart-*`) consumed via `components/charts/chartTheme.ts`, so every Recharts chart follows the active theme; tooltips share `ChartTooltip`.
- **Recharts** is the single chart library, behind a shared chart kit (`ChartCard` provides title, "as of" chip, `HowToRead` help, loading/empty/error states, ARIA label, and a visually-hidden data-table fallback).
- **TanStack Query** for server state (caching, retry semantics for idempotent GETs); **TanStack Virtual** for the ~3,100-row table.
- Routes: `/` (dashboard — the Watchlist nav item deep-links to `/?universe=watchlist`), `/company/:ticker`, `/portfolio`, `/compare?tickers=A,B,C`. Filters, universe, portfolio parameters, and compare selection serialize to URL query params — every view is shareable and bookmarkable.
- Accessibility: WCAG AA contrast; sentiment and grades never encoded by color alone (always paired with a label, number, or icon).

## 4. Error contract (RFC 7807)

All non-2xx responses return `application/problem+json`:

```json
{
  "type": "https://finanalyzer2.dev/errors/provider-unavailable",
  "title": "Data source temporarily unavailable",
  "detail": "Price data for NVDA is temporarily unavailable. Last synced data is shown.",
  "status": 503,
  "correlation_id": "01JGQ9..."
}
```

- `detail` is user-safe plain language (no stack traces, provider internals, or SQL); machine-readable `type` lets the frontend map error classes to presentation without string-matching messages.
- Every response (success and error) carries an `X-Correlation-ID` set by middleware; the structured logger emits the same ID, so a user-reported `correlation_id` pinpoints the exact server log line.
- A typed exception hierarchy (`ProviderError`, `NoDataError`, `ValidationError`, `ScoringError`, …) maps 1:1 to problem `type`s via FastAPI exception handlers.

**Frontend error infrastructure:** one typed API client error class parsed from the problem envelope; a global `ErrorBoundary` per route + per-chart (a broken chart must not blank the page); a `useRetry` pattern (idempotent GETs retry with backoff, mutations never auto-retry); a single toast system for background-action failures.

**Degradation over failure:** whenever partial data is usable, it is shown with its caveats rather than failing the whole view — a company page with 4 of 6 pillars is still worth rendering, with the gaps labeled. The full error taxonomy (data unavailable, provider outage, partial scoring, invalid input, section/page/action failure, stale data) is specified in the [user guide](user-guide.md#8-error-handling--user-transparency).

## 5. Non-functional requirements

| Area | Requirement |
|---|---|
| Performance | Ranking endpoint p95 ≤ 2 s cached / 5 s cold; company page p95 ≤ 1.5 s cached; ~3,100-row table virtualized at 60 fps scroll |
| Scalability | Full refresh of ~3,100 tickers ≤ 4 h on the free-tier stack; scoring run ≤ 10 min; portfolio optimization ≤ 5 s for N ≤ 50 |
| Reliability | Provider fallback chain; per-provider circuit breaker; jobs idempotent & resumable; partial-run isolation |
| Data quality | Schema validation on ingest; freshness per pillar; staleness flags; dedup on news |
| Security | **No auth in v1** (single-user, localhost-bound): bind to localhost by default, `/api/v1/admin/*` guarded by a shared no-op-ready dependency so an auth token can be added later without touching handlers; secrets via env; no PII stored; CORS locked to the frontend origin |
| Observability | Structured logs, job metrics (rows in/out, error rates), provider latency dashboard |
| Compliance | Prominent disclaimer on every page footer + analysis sections; "not financial advice" on AI content; source attribution on all data panels |
| Deployability | **Podman** containers (rootless, daemonless): `podman-compose` for api, worker, postgres, frontend; single-VM or workstation deploy target; `.env` config |

## 6. Related documents

- [Data sources & pipeline](data-sources.md) — providers, storage schema, ingestion jobs
- [API reference](api.md) — full endpoint list
- [Operations](operations.md) — deployment and configuration
- [Decisions & risks](decisions.md) — why these choices were made
