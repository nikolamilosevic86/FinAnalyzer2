# API Reference

← [Documentation index](index.md) · Related: [Architecture](architecture.md) · [User guide](user-guide.md)

All endpoints live under `/api/v1` (except health). Interactive OpenAPI docs are served at `/docs` on the API origin (default `http://localhost:8001/docs`). Request/response schemas are generated from Pydantic v2 models with `Field(description=...)`, so `/docs` is self-explanatory.

## 1. Endpoints

### Health

| Method | Path | Description |
|---|---|---|
| GET | `/healthz` | Liveness probe (no auth, no DB) |

### Universe & ranking

| Method | Path | Description |
|---|---|---|
| GET | `/universe/scope` · PUT `/universe/scope` `{"scope":"core"\|"full"}` | Analysis scope (core index members vs every company) with both sizes; PUT is 409 while a run is active |
| GET | `/universe?index=sp500\|europe&tickers=A,B,C&page=&page_size=` (omit `index` for all) | Tickers + metadata; `tickers=` filters to an explicit list (powers the watchlist universe) |
| GET | `/ranking?universe=sp500\|nasdaq100\|europe\|all&sector=&min_score=&tickers=&include_unscored=&page=&page_size=` | Ranked rows (score, grade, pillars, `rank_change`, `risk_band`, `annualized_vol`, `dividend_yield`, `price`, `change_1d`, `price_date`, `scored` — null = N/A). With `include_unscored=true`, companies that have prices but no score yet follow the scored rows (`score`/`grade`/`rank` null), and `scored_total` counts the scored ones. `universe` filters on the company index flags. Pagination + filtering server-side; ETag caching |

### Company

| Method | Path | Description |
|---|---|---|
| GET | `/company/{ticker}` | Profile, fundamentals, price meta |
| GET | `/company/{ticker}/prices?days=365` | Daily OHLCV series, `days` 1–3650 (up to 10 years of history), oldest first |
| GET | `/company/{ticker}/financials` | Annual statement history (revenue, net income, margins, EPS, assets, equity, debt, cash flow — newest first; null = N/A, `reason` when empty) |
| GET | `/company/{ticker}/news?window_days=7\|30\|90\|365` (default 30) | News + sentiment + aspects |
| GET | `/company/{ticker}/sentiment-series?window_days=7\|30\|90\|365` (default 90) | Daily sentiment aggregates |
| GET | `/company/{ticker}/analysts` | Consensus, distribution, targets |
| GET | `/company/{ticker}/intrinsic-value` | Graham V, margin of safety, inputs |
| GET | `/company/{ticker}/executives` | Officers + insider tx summary |
| GET | `/company/{ticker}/peers` | Peer tickers + their composite scores |
| GET | `/company/{ticker}/score-breakdown` | Pillar inputs, percentiles, model outputs |
| GET | `/company/{ticker}/analysis` | Short/long-term structured analysis + narrative |

### Portfolio

| Method | Path | Description |
|---|---|---|
| POST | `/portfolio/optimize` | Params → weights, metrics, frontier, explanation payload |
| GET | `/portfolio` | List of saved portfolios |
| GET | `/portfolio/{id}` | Saved portfolio + holdings + metrics |
| GET | `/portfolio/{id}/frontier` | Efficient frontier points |

### Compare

| Method | Path | Description |
|---|---|---|
| GET | `/compare?tickers=A,B,C` | Side-by-side metrics for 2–4 tickers |

### Admin

| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/admin/refresh?scope=universe\|prices\|fundamentals\|news\|analysts\|statements\|derived\|sentiment\|scoring` | Start the scope's job in the background; returns 202 `{scope, job, status}`, 409 while the same job is still running (auth) |
| GET | `/api/v1/admin/health` | Per-domain freshness + provider status (`healthy`/`degraded`/`open`/`unknown`, the worst domain from the canary probes in `provider_health`) |
| GET | `/api/v1/admin/providers` | Providers, their claimed domains and the same persisted status |
| POST | `/api/v1/admin/providers/{name}/test` | Run contract test for one provider (auth) |

### Pipeline ("Refresh all data")

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/pipeline` | Status: `state` (`idle`, `running`, `pausing`, `paused`, `stopping`, `completed`, `stopped`, `failed`), `progress` (0–1), `current_stage`, `message`, `published_runs`, per-stage `done`/`total`/`failed` |
| POST | `/api/v1/pipeline/start` | Start the full background refresh; 202 with the status, 409 if one is already active (auth) |
| POST | `/api/v1/pipeline/pause` | Pause after the current batch; 409 unless running (auth) |
| POST | `/api/v1/pipeline/resume` | Resume a paused run; 409 unless paused (auth) |
| POST | `/api/v1/pipeline/stop` | Stop after the current batch; data already stored is kept; 409 if nothing is active (auth) |

### ML model ("Initialize ML model")

| Method | Path | Notes |
|---|---|---|
| GET | `/api/v1/ml` | Latest training report, the user's `settings`, `effective` + `effective_reason` (is the ML pillar used right now?) and the initialise `run` progress. The report includes the quality `gate` (`min_mean_auc`, `min_win_share`, `min_mean_spread`), `mean_auc` (within-month), `win_share`, `mean_spread`, `label_definition`, `training_population`, `feature_set_version`, `feature_count`, rows trained, companies scored, per-year folds (`auc`, `top_bottom_spread`, `months`, …) and the top-10 feature importances. Fields an older or skipped run did not record are `null` |
| POST | `/api/v1/ml/initialize` | Download the training data (prices, statements, valuation ratios, ML training history), train + validate the model, re-rank; 202, 409 if any run is active (auth) |
| POST | `/api/v1/ml/stop` | Stop the initialise run; 409 if none is active (auth) |
| PUT | `/api/v1/ml/settings` | `{enabled, override_gate}` — use the model (default on) or skip it; `override_gate` accepts a model below the quality gate (auth) |

## 2. Input validation

Every external input is validated at the boundary with Pydantic v2 models (types, ranges, enums):

- Query params like `ticker`, `page`, `window_days` are typed and bounded (e.g., `window_days` limited to the allowed values, `page_size` ≤ 200).
- `ticker` route params are validated against the universe before use.
- Invalid input returns RFC 7807 problem+json with field-level detail — never a raw 500.

## 3. Error contract (RFC 7807)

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

- A 422 additionally lists `fields`: `[{"field": "page_size", "issue": "…"}]`. The submitted value is never echoed.
- An unhandled error is a 500 `internal-error` produced by the correlation middleware itself, so the body, the `X-Correlation-ID` header and the `unhandled_exception` log line share one ID.
- `detail` is user-safe plain language (no stack traces, provider internals, or SQL); machine-readable `type` lets the frontend map error classes to presentation without string-matching messages.
- Every response (success and error) carries an `X-Correlation-ID` set by middleware; the structured logger emits the same ID — a user-reported `correlation_id` pinpoints the exact server log line.
- Typed exception hierarchy (`ProviderError`, `NoDataError`, `ValidationError`, `ScoringError`, …) maps 1:1 to problem `type`s via FastAPI exception handlers — handlers never leak internals by default.

## 4. Security posture

- **No auth in v1** (single-user, localhost-bound deployment). `/api/v1/admin/*` routes go through a shared `require_admin` dependency (currently a no-op that binds to localhost) so an auth token can be added later **without touching handlers**.
- The API binds to localhost by default — never `0.0.0.0`.
- CORS is locked to the frontend origin, never `*`.
- Secrets only via environment variables; never logged, never in error messages.

## 5. Related documents

- [Architecture](architecture.md) — how the API layer is structured
- [Data sources](data-sources.md) — what backs each endpoint
- [Operations](operations.md) — ports, env vars, and how to run it
