# FinAnalyzer 2 — Agent Working Agreement

Project documentation: the linked series under `docs/` (start at `docs/index.md`) — user guide, architecture, data sources, methodology, ML/NLP pipeline, API reference, operations, decisions log, glossary. The original monolithic design document `design/product-design.md` remains as the historical design narrative; when the two disagree, `docs/` wins and the design doc should be updated to match.
Stack: **Python 3.12 / FastAPI** backend (`backend/`), **React 19 + TypeScript / HeroUI v3** frontend (`frontend/`), PostgreSQL, **Podman** containers.
Locked decisions (2026-12-21): free-tier data only; rule-based narratives (optional free NVIDIA NIM behind a feature flag); **no auth in v1**; universe = US screen + Euro Stoxx 50 + DAX; CLI-only backtests; Podman deployment.

These rules apply to **every** code change. When a rule conflicts with speed, the rule wins.

---

## 1. Test-Driven Development (mandatory)

No production code is written before a failing test exists for it. This is not negotiable, including for "small" changes.

**Red → Green → Refactor, in that order:**

1. **Red** — write a test that expresses the next small behavior and run it; confirm it **fails for the expected reason** (assertion failure, not import/typo error).
2. **Green** — write the minimal code that makes the test pass. No speculative features.
3. **Refactor** — clean up with tests green; re-run after each refactor step.

**Working rules:**

- State the failing-test evidence before implementing: run the test, show it fails, then implement. Never write implementation and tests in the same edit and claim TDD.
- One behavior per test. Test names describe behavior: `test_ranking_excludes_tickers_missing_ml_pillar`, not `test_ranking_2`.
- **Bug fixes start with a regression test** that reproduces the bug (fails), then the fix (passes). The test stays in the suite permanently.
- Refactors require zero test changes. If a refactor breaks tests, it changed behavior — stop and reassess.
- Do not weaken, skip, or delete an assertion to make a test pass. If the test is wrong, fix the test deliberately and say why.
- New code paths ship with tests in the same change. Untested code is not done.

**Test placement and tooling:**

| Layer | Tool | Location | Notes |
|---|---|---|---|
| Backend units (scoring pillars, portfolio optimizer, NLP aggregation) | `pytest` | `backend/tests/unit/` | Pure logic, no I/O; fast (< 1 s each) |
| Backend API | `pytest` + `httpx.AsyncClient` | `backend/tests/api/` | Test through the FastAPI app, not internal functions |
| Provider ingestion | `pytest` + recorded fixtures | `backend/tests/ingestion/` | **Never hit live vendor APIs in tests**; use saved response fixtures. Contract tests (§5.1.2 of the design doc) are the only live-touching suite and run on a schedule, not in CI per-commit |
| Scoring/portfolio math | golden-file tests | `backend/tests/golden/` | Known-input → known-score fixtures; catches silent numeric drift |
| Frontend logic (hooks, stores, pure helpers) | `vitest` | `frontend/src/**/*.test.ts(x)` | |
| Frontend components | `vitest` + Testing Library | alongside components | Query by role/label, not implementation details |

- Commands: backend `pytest` (from `backend/`), frontend `npm test` (from `frontend/`). Run the relevant suite before declaring work complete; run the full suite before finishing a task.
- Mocks are allowed at **external boundaries only** (HTTP providers, LLM clients, DB in unit tests). Do not mock the code under test.
- DB-touching tests use a real Postgres (Podman compose) or per-test transactions — mock-based DB tests have historically hidden type-serialization bugs (e.g., asyncpg rejecting values a fake accepted).

---

## 2. Secure coding (OWASP-aligned)

Security review is part of implementation, not a follow-up task. Apply these concretely:

**Injection & data access**
- All SQL via SQLAlchemy ORM/parameterized queries. Never build SQL with f-strings or `%` formatting — including in scripts and one-off migrations.
- Validate every external input at the boundary with **Pydantic v2** models (types, ranges, enums). Query params like `ticker`, `page`, `window` are typed and bounded (e.g., `window` capped to allowed values, `page_size` ≤ 200).
- Treat **all provider data (yfinance/Finnhub/EDGAR) as untrusted input**: validate schema and bounds on ingest before it reaches the DB or scoring engine (this is also the design doc's "error-as-data" defense, §5.3).

**Authentication & authorization**
- **No auth in v1** (single-user, localhost-bound — design doc §11 decision 3). Do not invent login flows, user tables, or JWT handling.
- Still required: `/admin/*` routes go through a shared `require_admin` dependency (currently a no-op that binds to localhost) so an auth token can be added later **without touching handlers**. Never inline an `if` check in a handler.
- Default-deny mindset: any new endpoint is public only if it is explicitly meant to be; the API must never bind to `0.0.0.0` by default.

**Secrets & configuration**
- Secrets only via environment variables / `.env` (gitignored). Never hardcode API keys, tokens, or connection strings — not even in tests, fixtures, or comments.
- Never log secrets or full provider payloads; log identifiers, not credentials.
- No secrets in error messages or exception text surfaced to the client.

**XSS & frontend**
- React escapes by default — never bypass it: no `dangerouslySetInnerHTML` for anything derived from data (news titles/summaries come from external feeds and are attacker-influenceable).
- Sanitize/allowlist any rich text; render external URLs with `rel="noopener noreferrer"`; validate `ticker` route params against the universe before use.

**SSRF & outbound calls**
- Provider base URLs come from config, never from user input. If a user-supplied URL is ever fetched (e.g., news images), validate scheme and host against an allowlist.

**Errors & information disclosure**
- API errors return generic messages + proper status codes; stack traces and internals go to logs only. Use FastAPI exception handlers, not ad-hoc try/except that leaks details.
- Fail closed: on provider/parse failure, return `N/A` with reason (per design doc §4.3 data-gap rules) — never partial data that looks valid.

**Dependencies & data protection**
- Pin dependencies; add a package only with justification (no new dep for something stdlib/an existing dep does).
- No PII is stored by design — keep it that way; don't add user-identifying data casually.
- CORS: only the frontend origin, explicitly configured — never `*`.

When introducing a new endpoint, external input, or dependency, state the OWASP-relevant considerations in the change summary.

---

## 3. Coding standards by language

**Python (backend, scripts)**
- PEP 8, formatted with **ruff format**; linted with **ruff** (line length 100). Both must pass with zero warnings before completion.
- Full type hints on all public functions (`-> None` included); `from __future__ import annotations` where helpful. Code must pass `mypy`/Pylance clean.
- Docstrings (Google style) on every public module, class, and function: what it does, args, returns, raises — and for scoring/portfolio functions, **the financial meaning and units** (e.g., "annualized volatility, decimal fraction").
- Naming: `snake_case` functions/variables, `PascalCase` classes, `UPPER_SNAKE` module constants. Booleans read as predicates (`is_stale`, `has_news`).
- Errors: raise specific exceptions (`ProviderError`, `ScoringError`), never bare `except:` or `except Exception: pass`. Log with the structured logger, never `print`.
- Pure functions by default; I/O at the edges (providers, repositories). Scoring math lives in pure, testable functions.
- No magic numbers in financial logic — named constants with units in the name (`HALF_LIFE_DAYS = 14`, `RISK_FREE_RATE_ANNUAL = 0.04`).

**TypeScript / React (frontend)**
- `strict: true` TypeScript; no `any` (use `unknown` + narrowing); no non-null `!` assertions on data from the API.
- ESLint + Prettier must pass clean. No unused exports/imports.
- Components: function components + hooks; props typed with explicit interfaces; components stay presentational where logic can be a hook (hooks are the testable unit).
- **HeroUI is the component system** (design doc §4.5): use HeroUI components and theme tokens; no ad-hoc styled components or one-off color values. Charts are wrapped in HeroUI `Card`.
- Server state via TanStack Query hooks (`useRanking`, `useCompany`, …) — no manual `useEffect` fetching.
- Every user-visible number follows the design doc's display rules: locale-formatted currency **in the security's reporting currency** (US names USD, European names EUR/etc. — see design doc §5.1.5), portfolio aggregates in the base currency via daily FX rates, 1-decimal percentages, sentiment never color-only (always label/number/icon), missing data as `N/A` with reason — never `0` or blank.
- Accessibility: WCAG AA contrast, ARIA labels on charts, keyboard operability (arrow-key rows, `Esc` closes modals), visible focus.

**General**
- Commits: small, single-purpose, imperative subject (`Add risk-band column to ranking table`). Tests included in the same commit as the code they cover.
- No dead code, no commented-out code, no TODO without an issue reference.
- Match existing patterns in the codebase first; consistency beats personal preference.

---

## 4. Documentation (mandatory for every change)

Every change ships **both** kinds of documentation in the same PR/commit as the code. Code without docs is not done.

**Technical documentation:**

- Docstrings on all public Python/TS symbols (see §3) — this is the baseline, not optional.
- New/changed REST endpoints: the OpenAPI schema is generated from Pydantic models — keep request/response models complete with `Field(description=...)` so `/docs` is self-explanatory.
- Architecture-level decisions (new provider, new pillar, schema change, new service): add a short entry to `docs/decisions.md` covering **what, why, alternatives considered**, and update the affected topic doc (`docs/architecture.md`, `docs/data-sources.md`, …) in the same change.
- DB schema changes: Alembic migration with an up/down and a comment explaining the change.
- New config/env vars: documented in `.env.example` with a one-line comment.
- Update `README.md` when adding a developer-facing capability (new command, new job, new test suite).

**User documentation (must be reachable in the product):**

User-facing features are not complete until a non-technical user can understand them **inside the app**:

- Every score, chart, metric, and wizard parameter gets a **"How to read this" explanation** via the shared help component (`HowToRead` popover/tooltip, design doc §4.5). Help copy lives in one central module (`frontend/src/content/help.ts`) — never inline per-screen strings, so copy is reviewable and consistent.
- New views/sections update the in-app guide: the onboarding callouts and any relevant empty states (design doc §4.5) must mention the feature.
- Substantial features (Portfolio Builder, Compare, scoring pillars) also get a page in the in-app documentation section (Help/Docs view in the frontend), written in plain language: what it shows, how to interpret it, what its limitations are. Financial terms follow the glossary in `docs/glossary.md` — link or reuse those definitions rather than re-inventing.
- **Narratives are rule-based by default** (design doc §7.4): narrative text comes from the deterministic template engine, is golden-file tested like scoring math, and uses hedged phrasing ("model estimates", "historically") — never predictions or advice. The optional NVIDIA NIM polish (`NARRATIVE_LLM_ENABLED`, default off) must fall back to the rule-based text on any failure and is always labeled "AI-polished, not financial advice". Never introduce OpenAI/Azure/Anthropic dependencies.
- Tone per design doc §4.5: numbers first, plain language, jargon only with an inline tooltip, hedged claims ("model estimates", "historically") — never predictions or advice.
- User docs are code-reviewed for accuracy like code: if the UI changes and the help copy no longer matches, that's a bug.

**Definition of done — checklist for every change:**

- [ ] Failing test written first; suite green afterward (relevant scope run, full suite before finish)
- [ ] Security review applied (§2) — inputs validated, secrets out of code, auth on protected routes
- [ ] Ruff/mypy (Python) and ESLint/Prettier/`tsc` (TS) pass clean
- [ ] Docstrings + OpenAPI descriptions updated
- [ ] User-facing help copy added/updated in the central help module; in-app docs updated if the feature is substantial
- [ ] README / design doc / `.env.example` updated where relevant
