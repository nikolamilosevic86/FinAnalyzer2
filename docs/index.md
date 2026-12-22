# FinAnalyzer 2 — Documentation

FinAnalyzer 2 is a web application that helps a long-term investor (1-year horizon) decide **which companies are worth investing in**. It ingests fundamentals, prices, news, analyst estimates, and executive data for the **S&P 500 (default), up to ~3,000 US-listed companies, and European large caps (Euro Stoxx 50 + DAX)**, scores each company on **six pillars** aggregated into a single **0–100 composite score**, and presents the results as a **ranked dashboard** — plus a company dashboard, a Compare view, and a Modern-Portfolio-Theory **Portfolio Builder**.

> **Disclaimer:** FinAnalyzer 2 is an information and research tool. It does not constitute financial advice, and no warranty is given as to accuracy or completeness. Users are responsible for their own investment decisions. See the [full disclaimer](glossary.md#3-disclaimer).

---

## Documentation map

| Document | What it covers | Audience |
|---|---|---|
| [User guide](user-guide.md) | How to use the app: dashboard, company page, watchlist, compare, portfolio builder, help affordances | Everyone |
| [Architecture](architecture.md) | System components, backend/frontend module layout, error contract, tech-stack decisions | Developers |
| [Data sources & pipeline](data-sources.md) | Providers per data domain, rate-limit math, contract tests, storage schema, ingestion jobs | Developers |
| [Ranking methodology](methodology.md) | The six scoring pillars, composite formula, grades, validation harness, research grounding | Developers, analysts |
| [ML & NLP pipeline](ml-pipeline.md) | Feature store, model lifecycle, drift monitoring, sentiment models, narrative engine | Developers |
| [API reference](api.md) | REST endpoints, RFC 7807 error contract, correlation IDs | Developers |
| [Operations](operations.md) | Deployment (Podman), configuration, scheduled jobs, admin endpoints, freshness/staleness | Operators |
| [Decisions & risks](decisions.md) | Locked decisions log and the risk register with mitigations | Everyone |
| [Glossary & references](glossary.md) | Financial/technical terms, academic references, disclaimer | Everyone |

## Reading paths

- **I just want to use the app** → [User guide](user-guide.md), then [Glossary](glossary.md) when a term is unclear.
- **I want to understand how scores are computed** → [Ranking methodology](methodology.md) → [ML & NLP pipeline](ml-pipeline.md).
- **I want to develop on the codebase** → [Architecture](architecture.md) → [Data sources & pipeline](data-sources.md) → [API reference](api.md). Also read the [working agreement](../.github/copilot-instructions.md) (TDD, security, coding standards).
- **I want to run/deploy it** → [Operations](operations.md).
- **I want to know why things are the way they are** → [Decisions & risks](decisions.md).

## Quick start

```bash
# 1. Configure
cp .env.example .env          # add FINNHUB_API_KEY / FRED_API_KEY if you have them

# 2. Run the stack (Podman)
podman-compose -f deploy/podman-compose.yaml up -d

# 3. Open
#    Frontend: http://localhost:8080
#    API docs: http://localhost:8001/docs
```

Full details, including seeding the universe and running tests, are in [Operations](operations.md).

## Historical documents

- [`design/product-design.md`](../design/product-design.md) — the original monolithic product design document. The topic documents above supersede it as the day-to-day reference; it remains the authoritative record of the full design narrative and is kept in sync with them.
- [`docs/implementation-plan.md`](implementation-plan.md) — the implementation plan (P0–P6), all tasks completed and ticked with verification notes. Kept as a historical record of what was built and in what order.

## Project status

All implementation phases (P0–P6) are complete: data plane, scoring engine, ML pillar, news NLP, company dashboard, narratives, Portfolio Builder, Compare view, and Podman deployment. CI runs backend (ruff, mypy strict, pytest with ≥ 70% coverage) and frontend (eslint, tsc, vitest with coverage) on every push.
