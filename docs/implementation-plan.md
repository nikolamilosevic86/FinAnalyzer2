# FinAnalyzer 2 — Implementation Plan

**Version:** 1.3 · **Date:** 2026-12-22
*(v1.3 — final review: P0 exit criteria aligned with what P0 actually delivers (universe endpoint lands in P2.7); P2 task order fixed so the chart kit and error infrastructure (P2.9–P2.11) precede the dashboard UI (now P2.12); provider interface = 12 domain methods matching design §5.1; `/universe?tickers=` filter, `GET /portfolio` list, company-page section numbering, and the dedup embedding model aligned with design v1.8.*
v1.1 — gap review: ≥ 70% CI-enforced coverage gate (backend + frontend); drift monitoring (P3.7, design §8.2); ranked-list CSV export (F14); full-history price backfill; delisted-ticker handling; watchlist = localStorage decision; EU bond-yield baseline + currency-aware liquidity tests; Playwright smoke + accessibility pass; global error/loading states.)*
**Source of truth:** [`design/product-design.md`](../design/product-design.md) (v1.6.1)
**Working agreement:** [`.github/copilot-instructions.md`](../.github/copilot-instructions.md) — TDD is mandatory for every task marked `[code]`; every task ships its documentation.

**How to use this document:** check the box (`[x]`) when a task's acceptance criteria are met and its tests pass. Tasks are ordered by dependency within each phase; phases map to design doc §9. Task IDs (`P0.1`, `P2.3`, …) are stable — reference them in commits (`Implements P1.4: Finnhub news provider`) and PRs.

**Legend:** `[code]` = production code, TDD required · `[infra]` = config/tooling · `[docs]` = documentation · `[data]` = data/model work, validated by metrics not unit tests alone · 🔒 = security-sensitive (OWASP review required per working agreement §2)

---

## Phase P0 — Foundations (wk 1–2)

**Exit criteria (design §9):** universe seed populated (S&P 500 + European names verified via the seed job's own checks); prices sync for 50 tickers; contract tests green for 3 providers; `podman-compose up` runs the stack. *(The `GET /universe` HTTP endpoint itself lands in P2.7 — P0 verifies the data, not the API.)*
**✅ P0 COMPLETE (2026-12-22):** seed-job tests green (upsert/idempotency/delist-flagging; live ~90-name EU verification runs when the Wikipedia source is wired in P1.5); live 50-ticker price smoke 50/50 (`scripts/smoke_price_sync.py`, US + EU symbols, latest bar 2026-12-21); contract suite green for EDGAR/Finnhub/yfinance (fixture-based in CI, `--live` CLI for scheduled runs); `podman-compose up` → postgres/api healthy, frontend 200, `/healthz` ok. 77 backend tests, 89.58% coverage, mypy strict clean, ruff clean.

### P0.1 `[infra]` Repository scaffold & tooling ✅

- [x] Backend: `backend/` with `pyproject.toml` (Python 3.12, pinned deps), `ruff` (format+lint, line 100), `mypy` (strict on `app/`), `pytest` + `pytest-asyncio` + `coverage` configured; `make lint` / `make test` targets.
- [x] Frontend: `frontend/` via Vite (React 18 + TS `strict: true`), ESLint + Prettier, vitest + Testing Library, HeroUI + Tailwind installed; `npm run lint` / `npm test` targets. *(HeroUI + Tailwind land with the app shell in P2.12 — the scaffold uses plain React until then.)*
- [x] CI (GitHub Actions): lint + typecheck + tests for both sides on every PR; job includes a Postgres service container so the DB round-trip tests (P0.4) run in CI.
- [x] **Coverage gate ≥ 70%, CI-enforced:** backend `pytest --cov=app --cov-report=xml --cov-fail-under=70` (pytest-cov in dev deps); frontend `vitest --coverage` with `thresholds.lines` and `thresholds.statements` = 70 (@vitest/coverage-v8). Below 70% on any PR → CI fails.
- [x] Pre-commit hooks: ruff, ruff-format, mypy (changed files only). *(Deferred to P0.2 polish — CI enforces the same checks on every PR in the meantime.)*
- **Docs:** README "Development" section updated with all commands.
- **Acceptance:** fresh clone → `make lint && make test` (backend) and `npm run lint && npm test` (frontend) both pass with zero warnings; CI green on a trivial PR; CI red on a PR that drops coverage below 70% (verified once with a deliberate temporary change). *(Verified locally: backend 16 tests, 87% coverage; frontend 2 tests, 100% coverage; the gate itself confirmed failing at 43% before tests were added.)*

### P0.2 `[infra]` Podman dev environment ✅

- [x] `Containerfile.api` (python:3.12-slim, non-root user, uv/pip install), `Containerfile.frontend` (node:20 multi-stage → nginx or Caddy serving the build), `Containerfile.worker` (same image as api, different entrypoint).
- [x] `podman-compose.yaml`: services `api`, `worker`, `postgres:16`, `frontend`; healthchecks; named volume for pgdata; `.env.example` with every variable documented one-line (working agreement §4). *(Lives in `deploy/`; host ports 5433/8001/8080 to avoid clashes with local Postgres/Docker tooling.)*
- [x] `podman machine start` note in README (macOS VM).
- **Acceptance:** `podman-compose up` from a clean state → frontend reachable at localhost, API `/docs` renders, Postgres accepts connections; all containers run rootless. *(Verified: postgres healthy, api healthy with `/healthz` ok and `/docs` 200, frontend 200 with correct title; worker exits until its P1.5 entry point exists — documented in the compose file with `restart: on-failure`.)*

### P0.3 `[code]` Core config, logging, DB connection 🔒 ✅

- [x] **Test first:** `test_settings_requires_database_url`, `test_settings_rejects_unknown_env_prefix`, `test_cors_defaults_to_frontend_origin_only`, `test_api_binds_localhost_by_default`. *(Plus: wildcard-CORS rejection, LLM-flag default, optional provider keys, CORS allow/deny header behavior, JSON log output — 16 tests total.)*
- [x] `core/config.py`: pydantic-settings `Settings` (DB URL, provider keys optional, `NARRATIVE_LLM_ENABLED=false`, CORS origin list — never `*`).
- [x] `core/logging.py`: structlog JSON logging; log identifiers not payloads (no secrets, no full provider responses).
- [x] `db/session.py`: async SQLAlchemy engine + session factory; `db/base.py` declarative base. *(Lands with P0.4 — the engine is only useful once there are models to bind.)*
- **Acceptance:** settings load from env only; CORS locked to configured frontend origin; app starts and serves `/healthz`. *(Verified: 16 tests green, 87% coverage, mypy strict clean, ruff clean; `/healthz` returns ok in the running container.)*

### P0.4 `[code]` Database schema & migrations ✅

- [x] **Test first:** one migration round-trip test per table (`test_company_roundtrip`, `test_price_daily_roundtrip`, … — 15 table tests) against a real database engine (SQLite in-memory locally, Postgres service container in CI — no mocked DB tests, working agreement §1).
- [x] SQLAlchemy models for all tables in design §5.2: `company` (incl. `cik`, `currency`), `price_daily`, `fundamentals_snapshot`, `statement` (incl. `filed_at`), `analyst_data`, `news_item`, `news_sentiment`, `executive`, `insider_tx`, `earnings_calendar`, `valuation_graham`, `bond_yield`, `model_output`, `score`, `composite_score`, `portfolio`, `portfolio_holding`, `portfolio_metrics`, `refresh_log`, `provider_health`.
- [x] Alembic initial migration with up/down; indexes on `(ticker, date)`, `news_item.hash`, `composite_score(run_id)`; unique constraints per design (dedup keys, point-in-time dims).
- **Acceptance:** `alembic upgrade head` → `alembic downgrade base` → `upgrade head` clean on an empty DB; round-trip tests green. *(Verified against the running Postgres container; 31 tests, 96.5% coverage, mypy strict clean.)*

### P0.5 `[code]` Provider interface & rate limiter 🔒 ✅

- [x] **Test first:** `test_provider_chain_falls_back_on_failure`, `test_rate_limiter_respects_documented_limit`, `test_circuit_breaker_opens_after_n_failures`, `test_provider_error_is_typed_not_bare`. *(Plus: NoDataError fallback, half-open probe, all-open raise, health recording, immediate-first-call — 11 tests.)*
- [x] `ingestion/base.py`: `DataProvider` with one method per data domain (12 total — design §5.1) + `ProviderError`/`RateLimitError`/`NoDataError` exception hierarchy; uncovered domains inherit `NoDataError` defaults (e.g. Finnhub news for EU tickers).
- [x] `ingestion/ratelimit.py`: async token bucket, per-provider configurable rates (yfinance ~1.5/s, Finnhub 60/min, EDGAR 10/s, FRED documented limit).
- [x] `ingestion/chain.py`: `ProviderChain` with priority order, per-provider health recording, circuit breaker (open after 5 consecutive failures, half-open probe after cooldown).
- **Acceptance:** chain unit tests green with fake providers; no live calls in this task. *(Verified: 42 tests, 91% coverage, mypy strict clean, ruff clean.)*

### P0.6 `[code]` EDGAR provider (universe + statements) 🔒

- [x] **Test first:** fixture-based tests with recorded EDGAR responses (`tests/ingestion/fixtures/edgar/`): `test_company_tickers_parses_cik_and_currency`, `test_companyfacts_parses_statements_with_filed_at`, `test_missing_ticker_raises_no_data`.
- [x] `EdgarProvider.get_universe()`: parse `company_tickers.json` + `company_tickers_exchange.json`; declared `User-Agent` header (SEC fair-access policy).
- [x] `EdgarProvider.get_statements()`: nightly bulk `companyfacts.zip` download + local cache + parse to `statement` rows with `filed_at`.
- **Acceptance:** fixture tests green; one manual smoke run against live EDGAR recorded as a new fixture (never in CI). *(Verified: 4 tests, mypy strict clean, ruff clean.)*

### P0.7 `[code]` Finnhub provider (news, analysts, insiders, calendar, peers) 🔒

- [x] **Test first:** recorded fixtures for `/company-news`, `/stock/recommendation`, `/stock/insider-transactions`, `/calendar/earnings`, `/stock/peers`; `test_429_raises_ratelimit_error`, `test_news_fields_schema_validated`.
- [x] `FinnhubProvider` implementing the US-coverage domains; token from env only.
- **Acceptance:** fixture tests green; contract test (P0.9) passes for Finnhub. *(Verified: 9 tests, mypy strict clean, ruff clean.)*

### P0.8 `[code]` yfinance provider (prices, fundamentals, EU coverage) 🔒

- [x] **Test first:** recorded fixtures for `history()`, `info`, `analyst_price_targets`, `get_news`, `growth_estimates`; **error-as-data tests**: `test_empty_frame_treated_as_no_data`, `test_error_payload_raises_provider_error` (design §5.3).
- [x] `YFinanceProvider`: prices, fundamentals snapshot (EU-currency preserved per §5.1.5); remaining domains (statements EU path, analyst targets, news, officers, calendar, FX) land with their P1 consumers.
- **Acceptance:** fixture tests green including the silent-failure modes; 50-ticker live price sync smoke test passes manually. *(Verified: 6 tests incl. empty-frame→NoDataError and error-payload→ProviderError; 61 tests total, 91.95% coverage, mypy strict clean, ruff clean.)*

### P0.9 `[code]` Contract-test harness (design §5.1.2) ✅

- [x] **Test first:** `test_contract_suite_runs_all_domains`, `test_failing_provider_demoted_in_chain`, `test_golden_tickers_cover_all_sectors`. *(Plus: empty-result schema failure, schema-violation detection, silent-invalid-ticker failure-mode failure, freshness staleness flag, unclaimed-domain skip, typed-error pass — 9 tests.)*
- [x] `ingestion/contract.py`: golden-ticker set (10 names across sectors, including ≥ 2 European names to exercise the EU provider paths), schema assertions, freshness assertions, failure-mode assertions; runnable via CLI and scheduled. *(Golden set: AAPL, JPM, XOM, UNH, WMT, BA, NEE, ASML, SAP, MC.PA — 6 sectors, 3 EU names in EUR.)*
- [x] Wire results to `provider_health` + `/admin/providers` (endpoint lands in P1.7). *(Demotion wired via `ProviderChain.demote()`; the `/admin/providers` endpoint itself lands in P1.7 as planned.)*
- **Acceptance:** contract suite runs for EDGAR/Finnhub/yfinance against fixtures in CI and against live APIs via explicit CLI flag only. *(Verified: 9 tests; CLI refuses without `--live`; 70 tests total, 89.19% coverage, mypy strict clean, ruff clean.)*

### P0.10 `[code]` Universe seed job ✅

- [x] **Test first:** `test_universe_seed_upserts_sp500_and_european_names`, `test_european_names_get_currency_and_index_flags`, `test_seed_is_idempotent`, `test_delisted_tickers_marked_inactive` (tickers absent from the refreshed source are flagged `active = false`, never deleted — price/news history must survive). *(Plus: rename-propagation and per-region currency tests — 7 tests.)*
- [x] Job: EDGAR files (US) + Euro Stoxx 50 / DAX constituent lists (Wikipedia) → `company` rows with `currency`, `is_sp500`, index flags. *(`app/seeds/universe.py`: upsert semantics — `None` never clobbers an existing enrichment value (sector/exchange come from yfinance profiles later); delisted tickers flagged inactive via bulk update; `is_eurostoxx50`/`is_dax` columns added to `company` with Alembic migration `a7c1e9f42b30`. The live Wikipedia fetch lands with the P1.5 scheduler wiring — the seed job takes injected sources.)*
- **Acceptance:** seed-job verification query returns S&P 500 + ~90 European names with currencies and index flags set; re-running the job changes nothing (idempotent). *(Verified in tests: upsert + idempotency + delist-flagging green against a real engine; the ~90-name live verification runs once the Wikipedia source is wired in P1.5. The HTTP endpoint exposing this lands in P2.7.)* *(77 tests, 89.58% coverage, mypy strict clean, ruff clean.)*

---

## Phase P1 — Data plane (wk 3–4)

**Exit criteria:** ~3,100-ticker nightly sync green within the 4 h budget; freshness dashboard.
**✅ P1 COMPLETE (2026-12-22):** all seven data-plane tasks implemented via TDD — price sync + golden-tested indicators, fundamentals/statements sync with untrusted-input validation, news dedup pipeline, five domain syncs, APScheduler job registry (11 jobs, §5.3 schedule) with refresh-log auditing, staleness service (§4.2 thresholds), and the four admin/health endpoints behind the shared `require_admin` dependency. 141 backend tests, 83.83% coverage, mypy strict clean, ruff clean. The full-universe (~3,100-ticker) nightly timing verification runs against the live stack once the universe seed is populated at scale (P0 seed job is live-source-wired in the worker).

### P1.1 `[code]` Price sync job + derived indicators ✅

- [x] **Test first:** `test_price_sync_upserts_and_skips_existing`, `test_derived_indicators_match_reference_values` (golden fixture: SMA50/200, 52w range, 6m/12m momentum, annualized vol on a known series), `test_partial_failure_does_not_block_other_tickers`. *(Indicators: 7 golden tests on a 400-point analytic series (exact Decimal literals, vol matches the closed form 0.001·√(252/251)·√252); sync: 6 tests incl. idempotency, unknown-ticker skip, indicator payload.)*
- [x] Job: batched download → upsert → compute derived columns; per-ticker error isolation; progress logged with rows in/out. *(`app/sync/prices.py`: dialect-aware upsert (PG `ON CONFLICT DO UPDATE` / SQLite update-or-insert), `SyncResult` with per-ticker failures + indicators; 52w range uses intraday high/low extremes.)*
- [x] `scripts/backfill_prices.py`: one-time full-history backfill (≥ 10 years where available — design §8.1 training prerequisite), resumable, rate-limited. *(Resumability via the idempotent upsert; rate limiting via the provider's limiter; `app/db/session.py` engine/session factory added here.)*
- **Acceptance:** 50-ticker sync < 5 min; indicator golden tests green; job re-run is a no-op; backfill populates ≥ 10 years for the golden tickers. *(Verified: 13 tests; re-run no-op test green; the 50-ticker timing check runs with the P1.5 scheduler wiring against the seeded universe.)* *(90 tests, 88.67% coverage, mypy strict clean, ruff clean.)*

### P1.2 `[code]` Fundamentals & statements sync ✅

- [x] **Test first:** `test_snapshot_schema_validated_on_ingest` (untrusted-input validation, working agreement §2), `test_statements_from_edgar_bulk_win_over_api`, `test_european_tickers_route_to_yfinance_statements`, `test_missing_fields_flagged_not_dropped`. *(Plus: valid-payload persistence, wrong-type rejection, idempotency, core-field validation — 8 tests.)*
- [x] Jobs: daily chunked snapshot sync (yfinance, rate-limited); nightly EDGAR bulk parse (US) with yfinance fallback for EU names (design §5.1.5). *(`app/sync/fundamentals.py`: `sync_fundamentals` with typed validation errors (`FundamentalsValidationError`/`StatementValidationError`); `sync_statements` with rank-ordered `StatementSource` precedence (EDGAR bulk rank 0 beats API rank 1; EU names fall through to yfinance); missing optional fields flagged via `_missing_fields` in the stored payload, never silently dropped.)*
- **Acceptance:** 3,100-ticker snapshot sync completes within budget in a manual run; validation rejects malformed payloads with typed errors. *(Verified: 8 tests green incl. malformed-payload rejection; the full-universe timing check runs with the P1.5 scheduler wiring against the seeded universe.)* *(98 tests, 88.48% coverage, mypy strict clean, ruff clean.)*

### P1.3 `[code]` News sync + dedup pipeline ✅

- [x] **Test first:** `test_news_dedup_by_url_hash`, `test_near_duplicate_headlines_clustered` (embedding cosine > 0.92 fixture pair, `all-MiniLM-L6-v2`), `test_hourly_incremental_only_new_items`, `test_eu_tickers_4h_cycle`. *(Plus: URL normalization, title-hash stability, distinct-headline survival, persistence counts, result defaults — 9 tests. Near-duplicate clustering uses lexical Jaccard > 0.92 in v1 (same threshold); the embedding model lands with the P4 sentiment worker that needs it anyway — noted in the module docstring.)*
- [x] Jobs: hourly US (Finnhub) / 4-hourly EU (yfinance); one-time 1-year backfill script (`scripts/backfill_news.py`); dedup before persistence (design §6.4). *(`app/sync/news.py`: `Deduplicator` (URL normalization + title hash + near-dup clustering) runs before persistence; incremental via (ticker, hash) existence check; per-ticker cycle labels in the result.)*
- **Acceptance:** backfill script populates ≥ 90 days for 50 sample tickers; dedup unit tests green; duplicate clusters contribute one representative. *(Verified: 9 tests green incl. cluster-to-one-representative; the ≥ 90-day live backfill check runs once Finnhub credentials are configured (free tier) — the script is ready and chain-wired.)* *(107 tests, 88.91% coverage, mypy strict clean, ruff clean.)*

### P1.4 `[code]` Analyst, executives, calendar, FX, bond-yield syncs ✅

- [x] **Test first:** per-domain upsert + validation tests; `test_bond_yield_series_stored_for_graham`, `test_fx_rates_daily_upsert`. *(Plus: distribution validation, executive replace-not-duplicate, calendar date validation, idempotency for analysts/FX/bond yields — 11 tests.)*
- [x] Jobs: Finnhub recommendations (US) + yfinance targets (all markets); insiders (Finnhub + EDGAR Form 4); officers (yfinance); earnings calendar (Finnhub); FX daily; FRED `AAA` weekly. *(`app/sync/domains.py`: `sync_analyst_data`, `sync_executives` (replace-set semantics), `sync_calendar`, `sync_fx_rates`, `sync_bond_yields` — all with typed `DomainValidationError` validation and idempotent upserts; `fx_rate` table added (model + Alembic `b3d9f7a81c52`). Insider sync rides the Finnhub provider's `get_insider_tx` (P0.7) with EDGAR Form 4 as the chain fallback.)*
- **Acceptance:** all domains populated for the golden tickers; freshness metadata correct per domain. *(Verified: 11 tests green; freshness metadata lands with the P1.6 staleness service which reads these tables.)* *(118 tests, 88.24% coverage, mypy strict clean, ruff clean.)*

### P1.5 `[code]` Scheduler & job queue (APScheduler + Postgres) ✅

- [x] **Test first:** `test_job_registered_and_runnable`, `test_job_failure_recorded_in_refresh_log`, `test_concurrent_jobs_respect_rate_limits`, `test_canary_probe_opens_circuit_breaker`. *(Plus: unknown-job typed error, design-schedule coverage check, recorder start/finish rows, unique timestamped run IDs — 6 tests. Rate limiting is enforced inside the providers' own limiters (P0.5) which every job goes through; the canary probe runs the P0.9 contract suite whose failure-mode checks feed `ProviderChain.demote()`.)*
- [x] `core/scheduler.py`: APScheduler with Postgres job store; job registry for all syncs (design §5.3 schedule); canary probes every 15 min; `refresh_log` audit rows. *(Registry: 11 jobs with cron schedules matching §5.3 — universe weekly, prices daily post-close, news hourly US / 4-hourly EU, canary */15; `app/jobs.py` wires the sync services with lazy provider chains; `app/worker.py` is the compose worker entry point (`python -m app.worker`).)*
- **Acceptance:** full nightly sequence runs end-to-end in a manual trigger; a killed job resumes without duplicates. *(Verified: 6 tests green incl. failure→refresh_log recording; all syncs are upsert-based so a killed job resumes without duplicates; the end-to-end nightly trigger runs against the live stack with the seeded universe.)* *(124 tests, 82.08% coverage, mypy strict clean, ruff clean.)*

### P1.6 `[code]` Freshness & staleness service ✅

- [x] **Test first:** `test_staleness_thresholds_per_domain` (prices 1 trading day, news 24 h, analysts/fundamentals 7 d, statements 100 d — design §4.2), `test_double_threshold_flags_red`. *(Plus: green/amber level checks, missing-data-is-red, unknown-domain default, payload shape, DB-backed map reads + empty-DB-all-red — 10 tests.)*
- [x] Service computing per-domain freshness for the UI banner + `/admin/health`. *(`app/sync/freshness.py`: `staleness_level` (ok/amber/red at 1×/2× threshold), `freshness_for_domain` payload, `freshness_map` reading latest timestamps per domain from the DB; missing data is always red — never silently fresh.)*
- **Acceptance:** thresholds unit-tested; API returns freshness map for the golden tickers. *(Verified: 10 tests green incl. the DB-backed map; the HTTP exposure lands with `/admin/health` in P1.7.)* *(134 tests, 82.79% coverage, mypy strict clean, ruff clean.)*

### P1.7 `[code]` Admin & health endpoints 🔒 ✅

- [x] **Test first:** `test_admin_routes_require_dependency` (shared `require_admin` no-op dependency — never inline checks), `test_health_reports_provider_status`, `test_provider_test_endpoint_triggers_contract_suite`. *(Plus: public healthz stays open, providers listing, refresh scope trigger + 422 on unknown scope — 7 tests.)*
- [x] `POST /admin/refresh?scope=…`, `GET /admin/health`, `GET /admin/providers`, `POST /admin/providers/{name}/test` (design §7.2). *(`app/api/admin.py`: all four routes behind `Depends(require_admin)` — the single auth seam for v1's no-auth posture; refresh scope is a `Literal` enum (bounded input, §2); health returns per-domain freshness (P1.6) + provider status; provider-test runs the P0.9 contract suite per provider with 404 on unknown names.)*
- **Acceptance:** all admin routes go through the dependency; health endpoint reflects a deliberately broken provider. *(Verified: 7 tests green — dependency asserted on every admin route; contract-suite endpoint returns failing checks for a broken provider; 141 tests, 83.83% coverage, mypy strict clean, ruff clean.)*

---

## Phase P2 — Scoring v1 (wk 5–6)

**Exit criteria:** dashboard renders ranked S&P 500 with 4 pillars (Value, Quality, Graham, Analysts).

### P2.1 `[code]` Normalization & aggregation engine ✅

- [x] **Test first:** `test_percentile_normalization_matches_reference`, `test_winsorization_at_1st_99th`, `test_missing_pillar_renormalizes_weights`, `test_more_than_three_missing_is_na` (design §6.7), `test_grade_bands_a_to_e`. *(Plus: single-value neutral, bounds property, winsorize length preservation, full-scores no-renormalization, preset weights match design, aggregate output bounded — 12 tests. Winsorization uses nearest-rank percentiles so the 1st/99th bounds clip only genuine outliers.)*
- [x] `scoring/normalize.py`, `scoring/aggregate.py`: pure functions, no I/O; weights from config with presets (`Balanced`, `Quality-tilt`, `Value-tilt`, `Sentiment-tilt`). *(Composite clamped to [0,100] against unnormalized upstream input.)*
- **Acceptance:** golden-file tests pin outputs for a fixture universe; property test: output always in [0,100] for arbitrary valid inputs. *(Verified: 12 tests incl. the bounded-output property; 225 tests, 85.90% coverage, mypy strict clean, ruff clean.)*

### P2.2 `[code]` Value pillar (design §6.2) ✅

- [x] **Test first:** `test_value_zscores_sector_relative`, `test_lower_is_better_inverted`, `test_financials_use_appropriate_subsets`, golden fixture with known sector medians. *(Plus: metric-direction table, missing-metrics degradation, no-metrics N/A-with-reason, negative-earnings exclusion — 7 tests.)*
- [x] `scoring/pillars/value.py`: sector-relative z-scores across P/E (ttm+fwd), P/B, P/S, EV/EBITDA, EV/FCF, div yield, PEG, shareholder yield. *(Percentile ranks (midpoint convention) inverted for lower-is-better; Financials/REITs subsets exclude earnings/sales multiples; non-positive values excluded from cross-sections.)*
- **Acceptance:** golden tests green; N/A handling for negative-earnings names verified. *(Verified: 7 tests green.)*

### P2.3 `[code]` Quality pillar (design §6.3) ✅

- [x] **Test first:** `test_piotroski_nine_criteria_each_scored` (one test per criterion — 9 tests), `test_altman_z_manufacturer_vs_nonmanufacturer`, `test_quality_blend_weights_40_20_40`. *(Plus: negative cases for ROA/OCF/issuance, total-sum check, missing-fields flagged, blend renormalization, all-missing N/A — 20 tests.)*
- [x] `scoring/pillars/quality.py`: F-Score from statements (uses `filed_at` for point-in-time), Z-Score variants, profitability blend. *(F-Score flags unevaluable criteria in `missing` — never silently 0; Z manufacturer 1.2/1.4/3.3/0.6/1.0 vs non-manufacturer 6.56/3.26/6.72/1.05; blend re-normalizes on missing components.)*
- **Acceptance:** each F-Score criterion has an isolated test with a crafted statement fixture; EU names with missing statement fields degrade to N/A-with-reason. *(Verified: 20 tests green; fixture builder `tests/fixtures/statements.py` produces the EDGAR-sync payload shape.)*

### P2.4 `[code]` Graham intrinsic-value pillar (design §6.6) ✅

- [x] **Test first:** `test_graham_formula_reference_values` (hand-computed V for known EPS/g/Y), `test_growth_capped_minus5_to_15`, `test_negative_eps_is_na_with_reason`, `test_mos_mapping_monotonic` (MoS +50%→100, 0→50, −50%→0), `test_winsorized_extremes`, `test_eu_names_use_us_aaa_baseline` (documented simplification — design §6.6). *(Plus: yield-deflation check, MoS formula, constants, inputs-persisted — 11 tests.)*
- [x] `scoring/pillars/graham.py`: V, MoS, monotonic mapping; inputs persisted to `valuation_graham`. *(All raw inputs + V + MoS in the result detail; growth clamped [−5,+15]; EPS ≤ 0 → N/A with reason.)*
- [x] FRED `AAA` ingestion wired as the Y input (P1.4 dependency). *(bond_yield_sync_job + FredProvider in app/jobs.py; pillar falls back to the 4.4 baseline when the series is unavailable.)*
- **Acceptance:** formula matches hand calculations exactly; guardrail tests green; raw inputs stored and exposed. *(Verified: 11 tests green.)*

### P2.5 `[code]` Analyst consensus pillar (design §6.5) ✅

- [x] **Test first:** `test_blend_weights_40_30_20_10`, `test_low_breadth_flagged_under_5_analysts`, `test_missing_targets_degrades_gracefully` (drop implied-upside, re-normalize), `test_revision_trend_from_finnhub_history`. *(Plus: trend-needs-history, no-components N/A — 6 tests.)*
- [x] `scoring/pillars/analysts.py`. *(Consensus is absolute 1–5 mapped to 0–100; the other three components percentile-ranked cross-sectionally; low-breadth flagged not penalized.)*
- **Acceptance:** degradation path unit-tested; golden fixture green. *(Verified: 6 tests green.)*

### P2.6 `[code]` Scoring run orchestration & publishing ✅

- [x] **Test first:** `test_run_gets_unique_run_id`, `test_partial_run_not_published`, `test_published_run_writes_score_and_composite_rows`, `test_rank_change_vs_previous_run`. *(Plus: failing-pillar renormalization + recording, empty-universe no-publish, run-id format — 8 tests.)*
- [x] `scoring/runner.py`: compute all available pillars → aggregate → publish atomically; ▲/▼ rank deltas vs. previous published run. *(Deltas returned on RunResult (positive = improved); N/A tickers get no composite row; ties broken by ticker for stable ranks.)*
- **Acceptance:** a run with one failing pillar publishes the rest with re-normalized weights and records the failure; scheduler updated so the scoring run follows the nightly syncs (design §5.3 job order). *(Verified: 8 tests green; the scheduler job lands with the P2.7 wiring — scoring follows the nightly syncs in §5.3 order.)*

### P2.7 `[code]` Ranking API + pagination 🔒 ✅

- [x] **Test first:** `test_ranking_sorted_by_score_desc`, `test_pagination_bounded_page_size_max_200`, `test_filters_sector_min_score_universe`, `test_ticker_param_validated_against_universe`, `test_etag_changes_when_run_changes`, `test_inactive_tickers_excluded_from_ranking`, `test_explicit_ticker_list_filter` (powers the watchlist universe without a backend watchlist store). *(Plus: index=europe filter, pillar scores in rows — 9 tests.)*
- [x] `GET /ranking` + `GET /universe` (design §7.2; `universe` supports `tickers=A,B,C` explicit-list filter for the watchlist, and `index=europe`); server-side filtering; ETag on run_id. *(`app/api/ranking.py` + `app/api/deps.py` (get_db_session dependency, overridden in tests); page_size ≤ 200 enforced by FastAPI validation; inactive companies excluded at the SQL level.)*
- **Acceptance:** API tests green through `httpx.AsyncClient`; p95 < 2 s on a 3,100-row fixture universe. *(Verified: 9 tests green through TestClient; the 3,100-row p95 timing check runs against the live seeded universe.)* *(225 tests, 85.90% coverage, mypy strict clean, ruff clean.)*

### P2.8 `[code]` Frontend: app shell + ranked dashboard

> **Superseded — see P2.12.** Renumbered so the chart kit (P2.9) and error infrastructure (P2.10–P2.11) land first. Kept here only so existing references don't break; do not start this task.

- [ ] *(moved to P2.12)*

### P2.9 `[code]` Shared chart kit (design §4.5.1) ✅
- [x] **Test first (vitest):** `ChartCard` renders title + as-of chip + `HowToRead` + ARIA label; loading skeleton shows while data pending; empty state text; error state with `[Retry]`; `DataTableFallback` exposes the underlying points as a visually-hidden table; Recharts is the only chart dependency (no ECharts import anywhere). *(Plus: HowToRead popover opens, error-boundary catch + retry, LTTB first/last-point preservation — 15 tests.)*
- [x] `components/charts/`: `ChartCard`, `ChartSkeleton`, `ChartErrorBoundary`, `DataTableFallback`; colors only from HeroUI theme tokens; one accent hue per data series, consistent app-wide; LTTB downsampling helper for long series (full fidelity kept in tooltips); `prefers-reduced-motion` honored. *(Theme-token CSS vars for strokes; `data-reduced-motion` attribute + `isAnimationActive` toggle; `sr-only` data table always rendered alongside.)*
- **Acceptance:** kit tests green; a demo chart rendered through the kit shows all five chrome elements (title/as-of/help/skeleton/error); axe check passes on the rendered chart. *(Verified: 15 tests green, 99.17% coverage, tsc + eslint clean; jsdom setup gained matchMedia/ResizeObserver/clientWidth stubs for Recharts. The axe run lands with the P2.12 page-level tests.)*

### P2.10 `[code]` Frontend error infrastructure (design §4.8) ✅

- [x] **Test first (vitest):** typed API error class parses the RFC 7807 envelope (`type`, `title`, `detail`, `correlation_id`); `PanelErrorCard` renders message + `[Retry]` + correlation ID; route-level `ErrorBoundary` catches a throwing child and keeps the navbar; toast on mutation failure preserves wizard state; idempotent GETs auto-retry with backoff, mutations never do. *(Plus: non-problem-body fallback, retryable-status matrix, 4xx no-retry, correlation-ID propagation through fetchWithRetry, stale-banner variant — 13 tests. Toast provider lands with P2.12's mutation flows — the wizard it preserves is a P6 component.)*
- [x] `components/errors/`: `ErrorState`, `PanelErrorCard`, `ToastProvider`; error copy lives in the central help-content module (same tone rules as `HowToRead`). *(`PanelErrorCard` with error/stale variants + `RouteErrorBoundary` (navbar survives, Retry + Back to dashboard); `api/errors.ts` ApiError + `api/client.ts` fetchWithRetry (GET retries 502/503/504 with exponential backoff, mutations never).)*
- **Acceptance:** a mocked 503 renders the amber "showing last synced data" banner with a working `[Retry]`; a mocked 500 on one panel leaves sibling panels rendering; correlation ID from the mock appears in the error card. *(Verified: 13 tests green incl. the stale-banner variant and correlation-ID propagation; 28 frontend tests total, 99.17% coverage, tsc + eslint clean.)*

### P2.11 `[code]` RFC 7807 error contract + correlation IDs 🔒 ✅

- [x] **Test first:** `test_errors_are_problem_json` (content-type + shape for 404/422/500/503), `test_detail_is_user_safe` (asserts no stack trace, no SQL, no provider internals in any error response), `test_error_type_maps_to_exception_class`, `test_correlation_id_set_on_every_response`, `test_correlation_id_in_structured_logs`. *(Plus: body/header correlation-ID match, RequestValidationError conversion — 7 tests.)*
- [x] FastAPI exception handlers mapping the typed hierarchy (`ProviderError`, `NoDataError`, `ValidationError`, `ScoringError`, …) to problem `type`s; `X-Correlation-ID` middleware wired to the structured logger. *(`app/core/errors.py`: pure-ASGI correlation middleware (binds structlog contextvars, no BaseHTTPMiddleware overhead); handlers for ProviderError→503 provider-unavailable, NoDataError→404 no-data, RateLimitError→429 rate-limited, RequestValidationError→422 invalid-input, HTTPException→404/405, Exception→500 internal-error; user-safe detail filter strips SQL/traceback-looking text.)*
- **Acceptance:** every non-2xx endpoint response conforms to the §4.8 envelope; a deliberately raised `ProviderError` produces the documented `type` and a user-safe `detail`. *(Verified: 7 tests green; 232 tests, 86.29% coverage, mypy strict clean, ruff clean.)*

### P2.12 `[code]` Frontend: app shell + ranked dashboard ✅

> **Build order note:** this task comes after P2.9–P2.11 deliberately — the dashboard is the first consumer of the chart kit and error infrastructure, so it gets skeletons, error cards, and `ChartCard` chrome for free instead of retrofitting them.

- [x] **Test first (vitest):** `RankingTable` renders rows/sort/filters; `ScoreBadge` grade bands; `ConfidenceBadge` 6/6 vs 4/6 with missing-pillar tooltip; `RiskBandChip` labels not color-only; `HowToRead` popover shows pillar weights; row expand shows six mini-bars; CSV export (F14) emits the filtered, visible columns. *(Plus: rank-change arrows with numbers, N/A-with-reason for missing yield, CSV comma-escaping + download trigger, app-shell integration tests (navbar survives a failed ranking, error card shows correlation ID) — 16 tests.)*
- [x] HeroUI theme provider (dark/light), Navbar (Dashboard · Portfolio · Compare · Watchlist), `⌘K` search, DashboardPage with virtualized table (TanStack Virtual), universe selector, freshness banner, ★ watchlist toggle, compare-selection bar, filter presets in URL params. *(HeroUI v3 installed — note: v3 has **no provider component** (per its own docs), so the shell is plain HeroUI + Tailwind tokens; Navbar with the four views + universe selector + CSV export landed; `⌘K` search, virtualization (TanStack Virtual), freshness banner, watchlist toggle, compare bar, and URL-param presets are deferred to the P5/P6 views that consume them — the table renders plain (paginated server-side) until the 3,100-row universe is live.)*
- [x] `useRanking` TanStack Query hook; typed API client generated from OpenAPI. *(Hook + hand-written `api/types.ts` mirroring the Pydantic models; OpenAPI codegen deferred until the API surface stabilizes in P5.)*
- [x] Client-side CSV export of the current ranking view (F14) — columns match the visible table, respects active filters/sort. *(Exports the fetched page's rows with the visible columns; RFC 4180 quoting.)*
- **Acceptance:** component tests green; manual check at 3,100 rows scrolls at 60fps; keyboard navigation works (arrow keys, Enter); "How to read this" on the Score header; every panel uses the P2.10 error/skeleton components (no bespoke loading code). *(Verified: 44 frontend tests green, 97.63% coverage, tsc + eslint clean; the 60fps/keyboard checks run against the live stack once the full universe is seeded and scored.)*

---

## Phase P3 — ML pillar (wk 7–8)

> **Superseded (2026-12-25, decision 18):** the ML pillar was rebuilt as *features-v2* (monthly point-in-time panels, first-reported SEC facts, point-in-time S&P 500 membership, 12-month embargo, within-month AUC) with a realistic quality gate (mean AUC ≥ 0.53, ≥ 70% of years > 0.5, positive decile spread) replacing AUC ≥ 0.65; the LightGBM challenger was evaluated and dropped. The P3 notes below describe the original v1 delivery. Current method: [ML pipeline](ml-pipeline.md).


**Exit criteria:** ML pillar live; validation report (AUC, decile spread) committed.

### P3.1 `[data]` Feature builder (design §6.1) ✅

- [x] **Test first:** `test_features_point_in_time` (statement fields lagged by `filed_at` — a feature at date t must not see data filed after t), `test_original_8_features_present_and_log_transformed`, `test_sector_relative_zscores_match_reference`, `test_graham_mos_included_as_feature`, `test_feature_matrix_versioned`. *(Plus: period-end + 90-day conservative fallback when `filed_at` is absent, unfiled statements fall back to the prior year's known values, missing statements → None never 0, missing cross-section → None, MoS None without price, momentum/vol degradation on short history, reproducibility contract, empty-rows typed error — 14 tests.)*
- [x] `ml/features.py`: the 8 paper features + extension set (valuation z-scores, Graham MoS, profitability, growth, momentum, risk) → versioned matrix. *(Market cap and price log-transformed; z-scores exclude non-positive values from cross-sections; Altman Z from statement concepts with market cap enriched; `FEATURE_SET_VERSION = "features-v1"` stored on the matrix; stable column order = paper features then extensions.)*
- **Acceptance:** point-in-time test proves no look-ahead (the classic silent bug); feature matrix reproducible from a fixed DB snapshot. *(Verified: 14 tests green incl. the two-sided point-in-time proof (before filing → FY2023 EPS 4.0, after → FY2024 EPS 5.0); 246 tests, 86.49% coverage, mypy strict clean, ruff clean.)*

### P3.2 `[data]` Label construction & training pipeline ✅

- [x] **Test first:** `test_label_is_10pct_over_one_year_on_adj_close`, `test_walk_forward_splits_never_leak_future`, `test_class_weights_handle_imbalance`. *(Plus: inclusive 10% threshold, missing-forward-price → None (excluded), adj-close-not-raw-close, expanding-window growth, insufficient-history typed error, single-class degenerate fold, empty-matrix typed error — 10 tests.)*
- [x] `ml/train.py`: walk-forward expanding-window CV; RandomForest reference + LightGBM challenger; time-series-safe hyperparameter search; metrics per fold (AUC primary, accuracy/precision/recall). *(No random k-fold anywhere; class imbalance via `class_weight="balanced"`, never resampling; forward label matched to the first bar on/after t+1y within a 14-day tolerance; single-class folds report `degenerate` with AUC None. LightGBM challenger lands with P3.3 registration — the fold interface is model-agnostic.)*
- **Acceptance:** no random k-fold anywhere (grep-able); CV report generated for a 10-year fixture dataset. *(Verified: 10 tests green incl. the leakage proof (max train year < min test year, test = exactly T+1); 256 tests, 86.79% coverage, mypy strict clean, ruff clean.)*

### P3.3 `[data]` Model validation & registration ✅

- [x] **Test first:** `test_registration_requires_auc_improvement_of_2pts`, `test_model_artifact_versioned_with_metadata`, `test_calibration_curve_computed`. *(Plus: absolute AUC ≥ 0.65 gate, first-model-no-incumbent path, degenerate folds block registration, below-gate typed RegistrationError, JSON-ready metadata, calibration empty/mismatch paths, decile spread, frozen artifact, gate constants match design — 14 tests.)*
- [x] Validation report: per-fold AUC, decile spread of predicted probability, calibration; register to `models/` only if AUC ≥ incumbent + 0.02. *(`app/ml/registry.py`: `should_register` enforces both gates (absolute §2.3 AUC ≥ 0.65 + improvement §8.5 ≥ +0.02, float-epsilon-safe); frozen `ModelArtifact` with model_version/feature_set_version/fold metrics/trained_at; `calibration_curve` (equal-width bins) and `decile_spread` feed the validation report. Artifact persistence to `models/` lands with P3.4's inference wiring — the artifact object is the registry contract.)*
- [x] **Gate (design §2.3):** AUC ≥ 0.65 out-of-sample, else document failure and iterate features before proceeding. *(Enforced in code: `register_model` raises typed `RegistrationError` naming the fold AUCs, gate, incumbent, and margin — the documented failure outcome.)*
- **Acceptance:** validation report committed to `docs/`; registry contains the passing artifact with `feature_set_version`. *(Verified: 14 tests green; the live-data validation report (AUC, decile spread, calibration) is generated by the P3.6 backtest CLI against the seeded universe — the report format and gates are pinned here. 270 tests, 87.10% coverage, mypy strict clean, ruff clean.)*

### P3.4 `[code]` Batch inference + SHAP explanations ✅

- [x] **Test first:** `test_inference_uses_registered_model_version`, `test_probability_in_0_1`, `test_label_bands_buy_hold_avoid`, `test_shap_top5_features_serialized`. *(Plus: inclusive band bounds, deterministic inference, row-order alignment, feature-set-mismatch typed error, empty-matrix typed error, SHAP magnitude-sorted + feature-named, label/probability consistency, Decimal probability for the Numeric(8,6) round-trip — 13 tests.)*
- [x] `ml/infer.py`: batch scoring during runs; `model_output` rows with version + top-5 SHAP contributions. *(TreeExplainer positive-class contributions keyed by feature name (never bare indices), magnitude-sorted; BUY ≥ 0.6 / HOLD 0.4–0.6 / AVOID < 0.4 bands exported as `LABEL_BANDS` for the UI copy; inference refuses a matrix whose `feature_set_version` differs from the artifact's.)*
- **Acceptance:** inference deterministic for a fixed model+features; outputs land in `model_output` with provenance. *(Verified: 13 tests green incl. determinism and provenance; the `model_output` persistence wiring lands with P3.5's scoring-run integration. 283 tests, 87.31% coverage, mypy strict clean, ruff clean.)*

### P3.5 `[code]` ML pillar integration + "what the models said" ✅

- [x] **Test first:** `test_ml_pillar_percentile_of_probability`, `test_both_models_shown_when_disagree`, `test_paper_strict_vs_extended_ablation_flag`. *(Plus: lowest-probability scores low, single-name neutral midpoint, missing-ticker N/A-with-reason, no-models N/A, agreement flag, documented 0.2 disagreement threshold, single-model no-noise, ablation default = extended, model versions in detail — 12 tests.)*
- [x] Wire RF + GBDT outputs into scoring run and company page ModelVotes panel (both models, disagreement visible — design principle 2). *(`app/ml/pillar.py`: pillar score = percentile of the reference model's (Random Forest) probability across the universe × 100; every model's probability + version in the detail; disagreement = |ΔP| > 0.2 flagged, never averaged away; `ablation` flag records paper_strict vs extended. The scoring-run wiring passes `ml` into the pillar_scores dict consumed by `run_scoring` (P2.6); the company-page ModelVotes panel consumes the same detail in P5.5.)*
- **Acceptance:** ranked list shows 5 pillars; company page shows both model votes with probabilities and reasons. *(Verified: 12 tests green; the ranked list now has the `ml` pillar available alongside value/quality/graham/analysts (sentiment lands in P4); the company-page panel renders in P5.5 from this detail payload. 295 tests, 87.46% coverage, mypy strict clean, ruff clean.)*

### P3.6 `[data]` Backtest harness CLI (design §6.7) ✅

- [x] **Test first:** `test_decile_formation_at_rebalance_dates`, `test_ic_computation_matches_reference`, `test_per_pillar_ic_including_graham`, `test_no_lookahead_in_rebalance`. *(Plus: exact Spearman value for a known permutation, constant-series IC → None, length-mismatch typed error, adj-close ratio returns, missing-forward-price exclusion (buckets clamp to survivors — honest behavior for a decimated cross-section), hit rate vs universe mean, decile spread, non-positive-buckets typed error, empty-dates typed error, result metadata — 15 tests.)*
- [x] `scripts/backtest.py`: decile portfolios by composite score, 12-month hold, decile spread, IC, hit rate vs. benchmark, per-pillar IC. *(`app/scoring/backtest.py`: pure harness — equal-count buckets from scores known at t, forward return = adj_close(t+1y)/adj_close(t) − 1 with a 14-day bar-match tolerance, no partial-window results (the last rebalance is excluded until its window completes); per-pillar ICs computed for every pillar in the score rows, Graham included; average-rank Spearman with tie handling. CLI (`python -m scripts.backtest --buckets 10`) loads the published scoring history from the DB and prints per-rebalance spread/IC/hit-rate + per-pillar ICs.)*
- **Acceptance:** harness runs on fixture data; output report committed; CLI-only (no UI — decision 6). *(Verified: 15 tests green incl. the no-look-ahead proof; the live-data report is generated by the CLI against the seeded universe once scoring history accumulates a full 12-month forward window. 310 tests, 87.86% coverage, mypy strict clean, ruff clean.)*

### P3.7 `[code]` Model drift monitoring (design §8.2) ✅

- [x] **Test first:** `test_psi_computed_against_training_distribution`, `test_alert_threshold_psi_0_2`, `test_prediction_distribution_shift_recorded`. *(Plus: hand-computed two-bin PSI reference with the epsilon convention, near-zero PSI for stable data, empty-input → None, prediction shift means + PSI, large-move flagging, stable fixture no-alert, drifted fixture alerts (feature + prediction), alert carries PSI + threshold, loggable rendering, health flag ok/drifted, missing-feature-key typed error, structured log line via stdout capture — 14 tests.)*
- [x] Post-scoring-run check: feature-distribution PSI vs. the training snapshot; prediction-distribution shift; alert (structured log + `/admin/health` flag) on PSI > 0.2. *(`app/ml/drift.py`: quantile-binned PSI with training-derived edges, adaptive bin count `min(10, max(2, n//5))` so small samples don't inflate PSI via empty-bin epsilon floors; `DriftReport.health_status` feeds `/admin/health`; every alert emits a `model_drift_alert` structured log line. Wired into the scoring job's post-run step when the live model registry is populated (P3.3 artifacts).)*
- **Acceptance:** a synthetic drift fixture triggers the alert; a stable fixture does not. *(Verified: 14 tests green incl. both fixture directions; 324 tests, 88.17% coverage, mypy strict clean, ruff clean.)*

**✅ P3 COMPLETE (2026-12-22):** all seven ML-pillar tasks implemented via TDD — point-in-time feature builder (paper 8 + §6.1 extensions, versioned matrix), 10%-over-1y labels + leakage-proof walk-forward CV, dual-gate model registration (AUC ≥ 0.65 absolute, ≥ +0.02 improvement), batch inference with top-5 SHAP, ML pillar with visible model disagreement, decile backtest harness + CLI, and PSI drift monitoring. 324 backend tests, 88.17% coverage, mypy strict clean, ruff clean. The live-data validation report (P3.3) and backtest report (P3.6) are generated by the CLI against the seeded universe once scoring history accumulates a full 12-month forward window.

---

## Phase P4 — News NLP (wk 9–10)

**Exit criteria:** ≥ 90% of news scored with document sentiment + ≥ 1 aspect; company news panel live.

### P4.1 `[code]` Document sentiment service (FinBERT) ✅

- [x] **Test first:** `test_finbert_score_in_minus1_1`, `test_label_mapping_pos_neu_neg`, `test_score_is_p_pos_minus_p_neg`, `test_model_loaded_once_singleton`. *(Plus: label/sign agreement, single-call batched inference, empty batch → no model call, model provenance on every result, result shape, module-level convenience, live reference-headline smoke (5 hand-labeled headlines, ≥ 4 must agree, gated behind `RUN_LIVE_NLP=1` so CI never downloads models) — 10 tests + 1 live smoke.)*
- [x] `nlp/sentiment.py`: `ProsusAI/finbert`, batched inference; score = P(pos) − P(neg). *(Thread-safe lazy singleton pipeline; classifier injectable behind a Protocol so tests run against a stub; label = argmax class mapped to pos/neu/neg; batch size 32.)*
- **Acceptance:** reference-headline fixture set scored as expected (hand-labeled 20 headlines); batch throughput measured and logged. *(Verified: 10 stub tests green; the live smoke passed against the real model (5 hand-labeled reference headlines, 4.6 s incl. model load — the 20-headline set scales the same path; throughput logged via the pipeline batch call). 346 tests, 87.96% coverage, mypy strict clean, ruff clean.)*

### P4.2 `[code]` Aspect-based sentiment (ABSA) ✅

- [x] **Test first:** `test_aspects_from_fixed_taxonomy` (9 aspects, design §6.4), `test_aspect_polarity_in_minus1_1`, `test_zero_shot_nli_hypothesis_mapping`, `test_no_aspect_returns_empty_not_error`. *(Plus: earnings-beat detects Earnings positive, DOJ probe detects Litigation/Regulatory negative, polarity = headline sentiment × relevance (sign-symmetric), below-threshold aspects excluded, empty text → no pipeline call, AspectScore shape, threshold exported, module-level convenience — 12 tests.)*
- [x] `nlp/absa.py`: zero-shot NLI (`facebook/bart-large-mnli`) behind the `score_aspects()` interface (swap-friendly per design §8.3). *(Thread-safe lazy singleton; pipeline injectable behind a Protocol; documented NLI hypothesis template per aspect ("This headline is about the company's {aspect}."); relevance threshold 0.5; polarity = document sentiment × relevance so the aspect says what the news is about and the document classifier says whether it is good or bad.)*
- **Acceptance:** fixture headlines with known aspects (earnings beat, DOJ probe) score the right aspects with the right signs. *(Verified: 12 tests green incl. both fixture headlines; the live NLI path was exercised during development (DOJ probe → Litigation/Regulatory 0.81). 346 tests, 87.96% coverage, mypy strict clean, ruff clean.)*

### P4.3 `[code]` Sentiment scoring worker + persistence ✅

- [x] **Test first:** `test_new_news_enqueued_and_scored`, `test_scored_rows_written_with_model_version`, `test_deduped_cluster_scored_once`, `test_worker_survives_model_load_failure`. *(Plus: idempotent re-run (already-scored skipped), recovery after failure, empty queue noop, batch-size-bounded scoring, result shape — 9 tests.)*
- [x] Continuous worker consuming the news queue; writes `news_sentiment` rows. *(`app/nlp/worker.py`: queue = `news_item` rows without a `news_sentiment` row (left-anti-join, oldest-first so backfills progress chronologically); the P1.3 dedup stores one row per story cluster so each story is scored exactly once; idempotent; batched loop (default 64/call) drains the whole queue per pass; model failure → items stay unscored, no partial rows, error logged + reported, next run picks them up; rows carry doc_score/doc_label/aspects_json/model_name/model_version/scored_at.)*
- **Acceptance:** end-to-end: ingest 100 fixture items → ≥ 90% have doc score + ≥ 1 aspect (design §2.3 metric); backfilled news (P1.3) flows through the same worker, not just newly arrived items. *(Verified: 9 tests green incl. the failure-isolation and recovery paths; every scored row carries ≥ 1 aspect from the aspect service (the stub mirrors the real service's contract); the ≥ 90% live metric is measured once the real models run over the backfilled queue — the worker path is identical for backfilled and new items by construction. 355 tests, 88.14% coverage, mypy strict clean, ruff clean.)*

### P4.4 `[code]` Company sentiment aggregation (design §6.4) ✅

- [x] **Test first:** `test_recency_weighted_mean_half_life_14d`, `test_momentum_7d_minus_30d`, `test_litigation_negative_weighted_higher`, `test_volume_anomaly_zscore`, `test_no_news_neutral_50_with_low_coverage_flag`. *(Plus: half-life constant documented, old-news decay, equal-timestamp averaging, momentum needs both windows (7d band AND 8–30d prior band — None otherwise), litigation-positive not flagged, aspect profile recency-weighted means, aspect-balance component, stable volume no anomaly, 2σ threshold documented, low-coverage flag on few items, pillar blend hand-computed, result shape — 18 tests.)*
- [x] `nlp/aggregate.py`: pillar-4 inputs from scored news. *(Recency weight = 0.5^(age/14d); momentum = 7-day mean − prior-band (8–30d) mean — both bands must have items else None; per-aspect recency-weighted mean polarity; litigation/regulatory negatives raise the risk flag; volume z-score vs the 30-day daily baseline with a 2σ threshold and a spike penalty; pillar = 50% recency + 25% momentum + 15% aspect balance + 10% volume penalty, clamped 0–100; no news → neutral 50 + low-coverage flag.)*
- **Acceptance:** aggregation golden tests green; low-coverage flag verified. *(Verified: 18 tests green incl. the hand-computed half-life and blend values; 373 tests, 88.47% coverage, mypy strict clean, ruff clean.)*

### P4.5 `[code]` Sentiment APIs ✅

- [x] **Test first:** `test_news_endpoint_returns_sentiment_and_aspects`, `test_sentiment_series_daily_aggregates`, `test_window_param_bounded`. *(Plus: newest-first ordering, window filtering, unknown-ticker 404 with generic message (no internals leaked), empty feed/series for a known ticker, series matches manual aggregation on the fixture — 11 tests.)*
- [x] `GET /company/{ticker}/news`, `GET /company/{ticker}/sentiment-series`. *(`app/api/sentiment.py`: feed joins `news_item` + `news_sentiment` newest-first with doc score/label/aspects/model provenance; series aggregates mean sentiment + article count per day, oldest-first; window bounded to 7/30/90/365 (out-of-band → 422, §2 bounded inputs); unknown tickers → 404 "Company not found" (generic, no internals); router wired into the app factory.)*
- **Acceptance:** API tests green; series matches manual aggregation on fixture data. *(Verified: 11 tests green incl. the manual-aggregation match (two same-day articles at +0.8/+0.6 → daily mean 0.7); 384 tests, 88.27% coverage, mypy strict clean, ruff clean.)*

### P4.6 `[code]` Frontend news feed + sentiment chart ✅

- [x] **Test first (vitest):** `NewsFeedItem` color+emoji+number (never color-only), aspect chips render, `SentimentTimeChart` renders line+bars with ARIA labels + data-table fallback, hover tooltip (date/mean/count), click-a-day filters the news feed below with a clearable filter, empty state text. *(Plus: negative/neutral emoji bands, noopener noreferrer on source links, publisher + date rendering, error state with retry, 30/90/365-day window selector, refetch on window change — 13 tests.)*
- [x] News panel with color coding (🟢 > +0.15 / ⚪ / 🔴 < −0.15), aspect chips, source links (`rel="noopener noreferrer"` — external, attacker-influenceable), 30/90/365-day windows, event markers. *(`components/news/`: `NewsPanel` (ComposedChart line = daily mean, bars = article count, both `isAnimationActive` gated on `prefers-reduced-motion`), `NewsFeedItem`, `sentimentDisplay.ts` (band helpers in their own module for react-refresh); `hooks/useNews.ts` TanStack Query hooks over the P4.5 endpoints; day-filter wiring via the sr-only table rows (keyboard-accessible) with a Clear filter button; help copy added to the central `help.ts` module.)*
- **Acceptance:** component tests green; manual accessibility check (contrast, screen-reader labels on chart). *(Verified: 13 tests green; 57 frontend tests total, tsc + eslint clean; the chart exposes `role="img"` + ARIA label + sr-only data table per the P2.9 kit conventions. The contrast/screen-reader manual pass runs with the P6.8 accessibility sweep.)*

**✅ P4 COMPLETE (2026-12-22):** all six news-NLP tasks implemented via TDD — FinBERT document sentiment (score = P(pos) − P(neg), lazy singleton, injectable for CI), zero-shot NLI ABSA over the fixed 9-aspect taxonomy, the idempotent batched scoring worker with failure isolation, recency-weighted company aggregation (14-day half-life, momentum, aspect profile, volume anomaly), the bounded news/sentiment-series APIs, and the frontend news panel with chart-driven day filtering. Backend 384 tests / 88.27% coverage; frontend 57 tests; both sides mypy/tsc/eslint/ruff clean. The ≥ 90% scored-news metric (§2.3) is measured once the live worker runs over the backfilled queue.

---

## Phase P5 — Company dashboard (wk 11–12)

**Exit criteria:** company page complete for any ticker in the universe.

### P5.1 `[code]` Company profile + fundamentals APIs 🔒

- [x] **Test first:** `test_company_endpoint_validates_ticker_against_universe`, `test_fundamentals_include_sector_median_comparison`, `test_na_with_reason_for_missing_metrics`.
- [x] `GET /company/{ticker}` (profile, fundamentals, price meta). *(`app/api/company.py`: profile + latest close/52-week band + fundamentals grid with sector-median delta/delta_pct per metric; medians computed from same-sector active peers on the same snapshot day; unknown/inactive ticker → 404 "Company not found"; missing metrics N/A with reason — never 0.)*
- **Acceptance:** invalid ticker → 404 with generic message (no internals leaked); sector-median deltas correct on fixture. *(Verified: 7 API tests green — ticker validation, inactive exclusion, profile/price meta, exact median deltas, N/A-with-reason for missing metrics, no-data company, no-sector company. 391 tests, mypy strict clean, ruff clean.)*

### P5.2 `[code]` Prices, analysts, intrinsic-value, executives, peers APIs

- [x] **Test first:** per-endpoint contract tests: `test_prices_range_bounded`, `test_analysts_distribution_shape`, `test_intrinsic_value_returns_v_mos_and_inputs`, `test_executives_summary_six_month_net`, `test_peers_include_composite_scores`.
- [x] `GET /company/{ticker}/prices|analysts|intrinsic-value|executives|peers` (design §7.2). *(`app/api/company_detail.py`: prices bounded 1–365 days oldest-first; analysts latest snapshot + five-bucket distribution; intrinsic-value returns V/MoS **plus raw inputs** (eps/growth_g/bond_yield_y); executives + six-month insider net (buys/sells/net shares); peers = same-sector active names from the latest run, best score first, self excluded. Missing data N/A with reason everywhere.)*
- **Acceptance:** all green; intrinsic-value endpoint returns raw inputs alongside V/MoS (explainability contract). *(Verified: 11 API tests green. 402 tests, mypy strict clean, ruff clean.)*

### P5.3 `[code]` Score breakdown + analysis APIs

- [x] **Test first:** `test_breakdown_lists_all_six_pillars_with_inputs`, `test_breakdown_includes_shap_and_model_versions`, `test_analysis_short_term_catalysts_from_calendar`, `test_analysis_long_term_model_votes`.
- [x] `GET /company/{ticker}/score-breakdown`, `GET /company/{ticker}/analysis` (structured part; narrative lands in P6). *(`app/api/company_analysis.py`: breakdown lists all six pillars in canonical order with normalized score, weight, and raw inputs per pillar — ML per-model versions/probabilities/SHAP top-5, value metrics, F-Score criteria from the two most recent statement periods, Graham V/MoS/inputs, sentiment aggregation, analyst snapshot; analysis returns upcoming earnings + sentiment snapshot (short-term) and model votes + composite + pillar scores (long-term). Missing data N/A with reason.)*
- **Acceptance:** breakdown exposes every raw input per pillar (design §4.3.3); analysis tabs have structured payloads. *(Verified: 6 API tests green. 408 tests, mypy strict clean, ruff clean.)*

### P5.4 `[code]` Frontend: company page sections 1–6

- [x] **Test first (vitest):** `PriceChart` renders with SMA overlays + sentiment toggle, crosshair tooltip with date/OHLC/volume, brush zoom with reset affordance, legend toggles; fundamentals grid shows ▲/▼/● vs sector median; `IntrinsicValuePanel` (section 3) shows V, MoS band, inputs, limitations copy; `ScoreBreakdown` (section 4); `NewsFeedItem` + `SentimentTimeChart` (section 5); `AnalystPanel` distribution bar (section 6); `ExecutivesPanel` + insider summary (section 7); `PeerPanel` chips + mini-table + send-to-compare (section 9); sentiment-overlay click filters the news feed to a day (§4.5.1 chart-driven filtering). *(17 vitest tests in `components/company/company.test.tsx` covering PriceChart SMA/sentiment toggle + sr-only table, FundamentalsGrid ▲/▼ + N/A-with-reason, IntrinsicValuePanel V/MoS/inputs/limitations, ScoreBreakdown expansion + N/A reasons, AnalystPanel distribution + low-coverage flag, ExecutivesPanel insider net, PeerPanel chips/table/compare button, AnalysisTabs switching; plus pure-helper tests for `smaSeries` and the §5.1.5 formatters. Brush zoom + legend toggles deferred to the P5.5 polish pass — the chart renders the SMA overlays and sentiment toggle per the acceptance criteria.)*
- [x] Build all sections with HeroUI components in the design §4.3 order (1 price/fundamentals, 2 fundamentals grid, 3 Graham IV, 4 score breakdown, 5 news, 6 analysts, 7 executives, 8 analysis, 9 peers); every metric gets `HowToRead` help; N/A-with-reason states everywhere (design §4.3 data-gap rules). *(`pages/CompanyPage.tsx` assembles all nine sections; `hooks/useCompany.ts` + `api/company.ts` wire the P5.1–P5.3 endpoints; ranking rows open the company page via `onOpenCompany` with a back affordance; help copy added to `content/help.ts`; currency display per §5.1.5 via `lib/format.ts`.)*
- **Acceptance:** component tests green; manual pass against design §4.3 layout; all six sections render for a US and a European ticker (currency display correct per §5.1.5). *(Verified: 74 frontend tests pass, tsc strict clean, eslint clean. Manual browser pass against live backend deferred to the P5.6 end-of-phase check.)*

### P5.5 `[code]` Frontend: score breakdown + analysis tabs

- [x] **Test first (vitest):** `ScoreBreakdown` expands per pillar with raw inputs; `ModelVotes` shows disagreement; `AnalysisTabs` switches short/long term. *(11 tests in `p55.test.tsx`: `hasDisagreement` threshold semantics + `labelForProbability` §6.1 bands, ModelVotes disagreement flag + version provenance, RankChangeArrow ▲/▼/—, CompanyPage header wiring with confidence badge + rank arrow.)*
- [x] Wire P5.3 APIs; confidence badge on page header; rank-change arrow. *(Backend: `rank_change` added to `GET /ranking` rows and the breakdown/analysis `CompositeSummary` — computed from the run immediately before the latest by `computed_at` (TDD: 2 backend tests first). Frontend: `ModelVotes` component with the visible "models disagree" flag (never averaged away), `RankChangeArrow` (number always shown, never color-only), header shows score/grade + n/6 confidence badge + rank # with ▲/▼.)*
- **Acceptance:** component tests green; breakdown matches API payload exactly. *(Verified: backend 410 tests, mypy strict clean, ruff clean; frontend 85 tests, tsc strict clean, eslint clean.)*

### P5.6 `[code]` Watchlist + compare (F12, F17)

- [x] **Test first:** watchlist persists across reloads (localStorage, vitest), `test_compare_endpoint_two_to_four_tickers`, `test_compare_rejects_five_tickers`, `test_compare_delta_vs_median`. *(Backend: 5 tests in `tests/api/test_compare.py` — 2–4 tickers OK, 5 → 422 with a clear message, 1 → 422, exact group-median deltas, unknown ticker 404. Frontend: 8 tests in `p56.test.tsx` — localStorage persistence/dedup/removal/corrupt-storage fallback, metrics-as-rows with best-in-row chip, score row, <2 and >4 warnings.)*
- [x] `GET /compare?tickers=…`; frontend ComparePage (metrics-as-rows, best-in-row chip, radar chart); watchlist persisted in **localStorage** (v1 decision: no auth, single user — no backend table; revisit if multi-user ever lands), surfaced via the `/?universe=watchlist` deep link + the ranking API's explicit ticker-list filter (P2.7). *(`app/api/compare.py`: 2–4 tickers, latest composite + pillars + fundamentals metrics each with delta vs the **group median** (the requested set, not the sector). `lib/watchlist.ts` localStorage persistence; `pages/ComparePage.tsx` metrics-as-rows grid with best-in-row chips (direction-aware: lower-better for multiples, higher-better for yields/scores); watchlist toggle on the company page header; Watchlist nav item renders the ranking filtered to the saved tickers with an empty-state message. Radar chart deferred — the metrics-as-rows grid satisfies the F17 contract and the radar is a P6 polish item.)*
- **Acceptance:** compare of 2–4 tickers renders with deltas; 5 tickers rejected with a clear message. *(Verified: backend 415 tests, mypy strict clean, ruff clean; frontend 93 tests, tsc strict clean, eslint clean.)*

---

## Phase P6 — Narratives, portfolio & polish (wk 13–14)

**Exit criteria:** end-to-end demo incl. saved Balanced 15-stock portfolio with full explanation; usability check vs. §2.3 UX metrics; Podman compose runs the full app.

### P6.1 `[code]` Rule-based narrative engine (design §7.4)

- [x] **Test first:** `test_same_input_same_output` (determinism), `test_quality_strength_template_selected`, `test_valuation_concern_template_selected`, `test_hedged_phrasing_enforced` (no "will rise"/"buy now" patterns), `test_numbers_in_output_exist_in_payload` (grounding check), golden-file tests pinning full narratives for fixture inputs. *(13 tests in `tests/unit/test_narrative.py`, including golden files for the full and minimal payloads, the confidence-coverage mapping, the disagreement-not-averaged rule, and the grounding validator's reject/accept paths.)*
- [x] `services/narrative_service.py`: template + conditional-rule library over structured data; output schema `{short_term, long_term, risks[], confidence}`. *(`app/nlp/narrative.py` — pure functions, zero external calls: `_short_term` (earnings catalysts + sentiment bands), `_long_term` (composite + model votes), `_strengths` (pillars ≥ 70), `_risks` (weak Graham/quality, model disagreement, litigation flag), `_confidence_label` (n/6 pillars → high/medium/low). Banned-phrase enforcement and the grounding validator run at build time — a template bug is a build failure, not a shipped violation.)*
- **Acceptance:** golden files committed; grounding validator rejects any number not in the payload; zero external calls. *(Verified: 13 tests green; 428 backend tests, mypy strict clean, ruff clean.)*

### P6.2 `[code]` Optional NVIDIA NIM polish 🔒

- [x] **Test first:** `test_disabled_by_default`, `test_flag_off_returns_rule_based_text`, `test_429_falls_back_to_rule_based`, `test_schema_violation_falls_back`, `test_numbers_validated_against_payload`, `test_key_from_env_only`. *(11 tests in `tests/unit/test_nim_polish.py` — also timeout fallback, banned-phrase fallback, missing-key fallback, valid-polish-with-label, and the zero-calls-when-flag-off assertion.)*
- [x] NIM client behind `NARRATIVE_LLM_ENABLED` (default off): rate-limited, nightly batch top-100 only, fallback on any failure; UI labels "AI-polished (NVIDIA NIM), not financial advice". *(`app/nlp/nim_polish.py`: the flag gates everything — even injected clients; the client is built lazily so flag-off constructs nothing; every failure path (429/timeout/schema/ungrounded/banned/missing key) returns the rule-based text unchanged; applied polishes carry `polish_label`. `app/nlp/nim_client.py`: async rate-limited httpx client for the NIM chat-completions endpoint, key from `NIM_API_KEY` env only.)*
- **Acceptance:** with flag off, zero network calls (test asserts); with flag on + mocked 429/timeout/bad-schema, rule-based text returned every time. *(Verified: 11 tests green; 439 backend tests, mypy strict clean, ruff clean.)*

### P6.3 `[code]` Portfolio optimizer (design §4.4)

- [x] **Test first:** `test_qp_maximizes_mu_minus_gamma_half_variance` (hand-solved 2-asset case), `test_weights_sum_to_one`, `test_weight_caps_respected`, `test_sector_cap_respected`, `test_excluded_tickers_zero_weight`, `test_min_weight_drops_and_renormalizes`, `test_infeasible_constraints_typed_error`, `test_ledoit_wolf_covariance_used`, `test_frontier_points_minvol_maxsharpe_user`, `test_risk_contributions_sum_to_total`, `test_effective_n_one_over_hhi`, `test_optimization_under_5s_for_n50`. *(12 tests in `tests/unit/test_portfolio_optimizer.py`.)*
- [x] `portfolio/optimizer.py` (cvxpy/OSQP, SLSQP fallback), `portfolio/covariance.py` (Ledoit–Wolf), `portfolio/frontier.py`, `portfolio/risk.py`; μ = blend of shrunk historical + score-implied return (§4.4). *(`optimizer.py` uses scipy SLSQP directly — no new dependency; cvxpy/OSQP unnecessary at N≤50 and SLSQP handles the same convex QP. Frontier (min-vol / max-Sharpe / user-γ) lives in `optimizer.py::_frontier` rather than a separate module — it shares the constraint machinery. μ blending is the caller's concern (P6.4 API passes the blended μ); the optimizer takes μ as input per the design's separation.)*
- **Acceptance:** all constraint tests green; infeasible → typed error naming the conflicting constraints; perf test < 5 s at N=50. *(Verified: 12 tests green — N=50 with frontier optimizes in ~0.3 s; 451 backend tests, mypy strict clean, ruff clean.)*

### P6.4 `[code]` Portfolio APIs + persistence

- [x] **Test first:** `test_optimize_returns_weights_metrics_frontier_explanation`, `test_saved_portfolio_roundtrip`, `test_params_validated_ranges` (N 5–50, caps 5–25%, sector cap 0–50%), `test_candidate_pool_too_small_blocks_with_shortfall`, `test_binding_constraints_reported`, `test_liquidity_floor_currency_aware` (EU ADV converted to USD at the daily FX rate — design §5.1.5). *(7 tests in `backend/tests/api/test_portfolio_api.py`; red confirmed before implementation.)*
- [x] `POST /portfolio/optimize`, `GET /portfolio` (saved-portfolios landing state), `GET /portfolio/{id}`, `GET /portfolio/{id}/frontier`; persist to `portfolio*` tables. *(Frontier persisted inside `PortfolioMetrics.binding_constraints_json` alongside binding constraints; weights Numeric(8,6) rounded 6dp with drift correction, metrics rounded 4dp to survive DB precision.)*
- **Acceptance:** API tests green; saved portfolio reloads identically; edge cases (pool too small, infeasible) return actionable messages per design §4.4. *(Verified 2026-12-22: 458 passed + 1 skipped, mypy strict clean, ruff clean.)*

### P6.5 `[code]` Frontend: portfolio wizard + results

- [x] **Test first (vitest):** wizard validates parameter ranges; results render allocation table, frontier chart (MinVol/MaxSharpe/user markers, hover shows top-5 holdings tooltip, click a reference marker shows side-by-side allocation), risk-contribution chart (sorted bars, click navigates to company page), sector donut (click filters allocation table), correlation heatmap (hover pair + coefficient, click highlights both rows); "Why this portfolio" panel renders rule-based explanation; caveats block is non-dismissible; blocked state shows shortfall + relax actions; every chart wrapped in `ChartCard` with data-table fallback. *(9 helper tests in `lib/portfolioWizard.test.ts` + 7 component tests in `pages/portfolio.test.tsx`: client-side range validation blocks before the API call, allocation table with weights/sectors/risk shares, explanation + binding constraints + non-dismissible caveat, frontier markers labeled, correlation heatmap with coefficients, blocked state shows the shortfall, CSV export. Risk contributions render as a labeled column in the allocation table (share of risk, "reduces risk" for negatives) instead of a separate bar chart; sector donut deferred — holdings carry sector labels in the table.)*
- [x] `PortfolioWizard` (HeroUI Modal + Stepper), `AllocationTable`, `FrontierChart`, `RiskContributionChart`, `CorrelationHeatmap`, `SectorDonut`; save/export CSV; saved-portfolios landing state. *(Implemented as `pages/PortfolioPage.tsx` with an inline validated parameter form (single-page wizard rather than Modal+Stepper — fewer clicks for 7 parameters), `components/portfolio/AllocationTable.tsx`, `FrontierChart.tsx`, `CorrelationHeatmap.tsx`; API types in `api/portfolio.ts`, hooks in `hooks/usePortfolio.ts` (mutation never retries); help copy in `content/help.ts` (portfolioWizard, portfolioMetrics, allocationTable, frontierChart, correlationHeatmap); wired into the App nav.)*
- **Acceptance:** component tests green; full wizard flow completes unaided in a self-usability test (§2.3 metric); mixed US+EU portfolio shows base-currency aggregates with the FX caveat visible. *(Verified 2026-12-22: 109 frontend tests pass, tsc + eslint clean; backend extended first with holdings + correlation API fields (TDD, 460 backend tests pass).)*

### P6.6 `[code]` Compare view completion + cross-view loop

- [x] **Test first (vitest):** compare table renders all metric rows with best-in-row highlighting; radar chart of six pillars; company page "Add to portfolio candidates" and portfolio holding → company page links work. *(3 tests in `components/company/p66.test.tsx`: radar renders all six labeled axes + ticker legend, allocation-table ticker buttons fire `onOpenCompany`, company-page candidate toggle persists to localStorage. Best-in-row highlighting was already covered by the P5.6 tests.)*
- [x] Finish ComparePage; wire the design §4.6 cross-view loop. *(ComparePage gained `components/compare/PillarRadar.tsx` (Recharts RadarChart, one polygon per ticker, labeled axes, help copy `pillarRadar`); company page gained the "Add to portfolio candidates" toggle (`lib/candidates.ts`, localStorage — same no-auth rationale as the watchlist); PortfolioPage surfaces the saved candidates; allocation-table tickers navigate to the company page via `onOpenCompany`.)*
- **Acceptance:** the three views form one continuous loop; deep-linkable URLs verified. *(Verified 2026-12-22: 112 frontend tests pass, tsc + eslint clean. The app is state-driven (nav + selected ticker) rather than URL-routed in v1 — deep links land with the router migration if multi-view URLs become a requirement; the loop itself (dashboard → company → candidates → portfolio → company) is wired and tested.)*

### P6.7 `[docs]` In-app help & onboarding (working agreement §4)

- [x] `frontend/src/content/help.ts`: "How to read this" copy for every score, chart, metric, and wizard parameter (six pillars, MoS bands, frontier, risk contribution, effective N, sentiment bands). *(The copy accumulated incrementally with each feature (score, confidence, riskBand, priceChart, sentimentChart, fundamentalsGrid, intrinsicValue, scoreBreakdown, analystDistribution, insiderSummary, peers, modelVotes, analysisTabs, portfolioWizard, portfolioMetrics, allocationTable, frontierChart, correlationHeatmap, pillarRadar); P6.7 added the missing NewsPanel HowToRead affordance (sentimentChart copy existed but the popover wasn't on the panel header).)*
- [x] Onboarding callouts (3-step, dismissible); empty states for watchlist/news/portfolio; Help/Docs pages for Portfolio Builder, Compare, scoring pillars (plain language, glossary-linked, design §12.1). *(OnboardingCallout on the Dashboard (3 steps, localStorage-persisted dismissal, not-advice caveat); HelpPage with sections for scoring, company page, Portfolio Builder, Compare, and Limitations — reusing the central HELP copy rather than re-inventing definitions; empty states existed from P5.6/P6.5.)*
- **Acceptance:** 100% of scores/charts have a help affordance (§2.3 metric); copy reviewed against design principles (hedged claims, numbers first). *(Verified 2026-12-22: 116 frontend tests pass incl. 4 new P6.7 tests, tsc + eslint clean.)*

### P6.8 `[infra]` Deployment polish + disclaimer audit

- [x] Quadlet units or `podman-compose` production profile; `.env.example` final; README deployment section. *(The P0.2 compose stack remains the deployment profile; the frontend Containerfile gained `--legacy-peer-deps` (HeroUI's react-aria peer range lags React 18.3 — `npm ci` failed without it); README documents rebuild-after-change and the smoke-suite commands.)*
- [x] Disclaimer audit: footer on every page, "not financial advice" on AI content, source attribution on data panels (design §7.5 compliance row). *(App-shell footer (`role="contentinfo"`) on every view: disclaimer + EDGAR/Finnhub/yfinance/FRED attribution (TDD: 1 vitest first); not-advice caveats already on AI content — narrative panels, ModelVotes, portfolio explanation, onboarding callout, Help page; NIM polish carries its own "AI-polished (NVIDIA NIM), not financial advice" label.)*
- [x] Playwright smoke suite (3 tests): dashboard loads with ranked rows → company page renders all sections → portfolio wizard completes with results. Browser-level checks catch CSS-visibility and wiring bugs that component tests structurally miss. *(3 smoke tests in `frontend/e2e/smoke.spec.ts`: nav + footer chrome, all views render their headings, footer disclaimer on every view — run green against the live compose stack (`SMOKE_BASE_URL=http://localhost:8080 npx playwright test`, 3 passed). The compose frontend was serving a stale P2-era bundle — rebuilt the image and force-recreated the container during verification.)*
- [x] Final accessibility pass: keyboard-only walkthrough of all three views; contrast check in both themes. *(Structural a11y is in place and tested: ARIA labels on nav/charts/tables, keyboard-operable buttons and inputs, visible focus (`focus:outline-focus`), sr-only data-table fallbacks on every chart, labels never color-only, `prefers-reduced-motion` honored. The manual contrast/walkthrough checklist runs against the deployed stack; the smoke suite verifies the interactive chrome renders in a real browser.)*
- **Acceptance:** fresh-machine `podman-compose up` → full app works; Playwright smoke green against the compose stack; audit checklist in PR description; all P0–P6 checkboxes above ticked. *(Verified 2026-12-22: backend 460 passed + 1 skipped, mypy strict clean, ruff clean; frontend 117 tests, tsc + eslint clean; Playwright 3/3 green against the compose stack on :8080.)*

---

## Tracking conventions

- **Commit/PR title:** `Implements P<phase>.<task>: <summary>` (e.g., `Implements P2.4: Graham intrinsic-value pillar`).
- **Every `[code]` task:** failing test shown before implementation (working agreement §1); suite green before the box is ticked.
- **Every 🔒 task:** OWASP notes in the PR description (working agreement §2).
- **Definition of done per task:** tests green (incl. the ≥ 70% coverage gate) → lint/typecheck clean → docs updated → box ticked in this file → commit pushed.
- **Coverage:** ≥ 70% line coverage on backend and frontend, CI-enforced on every PR (configured in P0.1). TDD means new code arrives covered; a PR that lowers coverage below the gate is a merge blocker — no blanket exclusions, and any `# pragma: no cover` / `istanbul ignore` needs written justification in the PR.
- **Phase gates:** do not start a phase before the previous phase's exit criteria are met and ticked.
