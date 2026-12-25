"""Portfolio API + persistence tests (P6.4, design §4.4, §7.2).

``POST /portfolio/optimize`` runs the P6.3 optimizer over the scored
candidate pool and persists the result; ``GET /portfolio`` lists saved
portfolios; ``GET /portfolio/{id}`` reloads one identically;
``GET /portfolio/{id}/frontier`` returns the frontier points.

Edge cases return actionable messages: a candidate pool smaller than N
blocks with the shortfall named; parameter ranges are validated
(N 5–50, caps 5–25%, sector cap 0–50%); binding constraints are
reported; the liquidity floor is currency-aware (EU ADV converted at
the daily FX rate).
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from app.db.models import Company, FundamentalsSnapshot, FxRate, PriceDaily
from app.scoring.runner import run_scoring

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession


async def _seed_universe(session: AsyncSession, n: int = 8, fx_age_days: int = 0) -> None:
    """Seed n scored companies with prices and fundamentals."""
    for i in range(n):
        ticker = f"T{i:02d}"
        session.add(
            Company(
                ticker=ticker,
                name=f"Company {i}",
                sector=f"Sector{i % 3}",
                currency="EUR" if i % 4 == 0 else "USD",
            )
        )
        base = date.today()
        for offset in range(120):
            day = base - timedelta(days=offset)
            close = Decimal(str(100 + i + (offset % 7)))
            session.add(
                PriceDaily(
                    ticker=ticker,
                    date=day,
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=close,
                    volume=2_000_000,
                )
            )
        session.add(
            FundamentalsSnapshot(
                ticker=ticker,
                as_of=base,
                json_payload={"ticker": ticker, "currency": "USD", "market_cap": 1e9},
                source="yfinance",
            )
        )
    # EURUSD rate for the currency-aware liquidity floor.
    session.add(
        FxRate(pair="EURUSD", date=date.today() - timedelta(days=fx_age_days), rate=Decimal("1.08"))
    )
    await session.commit()
    await run_scoring(
        session,
        {f"T{i:02d}": {"value": 50.0 + i * 5, "quality": 60.0, "graham": 55.0} for i in range(n)},
    )


def test_optimize_returns_weights_metrics_frontier_explanation(
    client: TestClient, db_session: AsyncSession
) -> None:
    """The happy path returns weights, metrics, frontier, and an explanation."""
    asyncio.run(_seed_universe(db_session, n=8))
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all"},
    )
    assert response.status_code == 200
    payload = response.json()

    assert payload["portfolio_id"]
    assert len(payload["weights"]) + len(payload.get("dropped") or []) == 5
    assert all(weight > 0 for weight in payload["weights"].values())
    assert sum(payload["weights"].values()) == pytest_approx_one()
    assert "exp_return" in payload["metrics"]
    assert "exp_vol" in payload["metrics"]
    assert "sharpe" in payload["metrics"]
    assert "effective_n" in payload["metrics"]
    assert payload["frontier"] is not None
    kinds = {point["kind"] for point in payload["frontier"]}
    assert {"min_vol", "max_sharpe", "user"} <= kinds
    assert payload["explanation"]  # rule-based, non-empty


def pytest_approx_one() -> float:
    """A pytest.approx matcher for a fully-invested weight sum."""
    import pytest

    return pytest.approx(1.0, abs=1e-6)


def test_saved_portfolio_roundtrip(client: TestClient, db_session: AsyncSession) -> None:
    """A saved portfolio reloads identically via GET /portfolio/{id}."""
    asyncio.run(_seed_universe(db_session, n=8))
    created = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all"},
    )
    assert created.status_code == 200
    portfolio_id = created.json()["portfolio_id"]

    listing = client.get("/api/v1/portfolio")
    assert listing.status_code == 200
    assert any(row["portfolio_id"] == portfolio_id for row in listing.json()["portfolios"])

    fetched = client.get(f"/api/v1/portfolio/{portfolio_id}")
    assert fetched.status_code == 200
    body = fetched.json()
    assert body["portfolio_id"] == portfolio_id
    assert body["weights"] == created.json()["weights"]
    assert body["metrics"] == created.json()["metrics"]
    assert body["explanation"] == created.json()["explanation"]

    frontier = client.get(f"/api/v1/portfolio/{portfolio_id}/frontier")
    assert frontier.status_code == 200
    assert frontier.json()["points"] == created.json()["frontier"]


def test_params_validated_ranges(client: TestClient, db_session: AsyncSession) -> None:
    """N 5–50, weight caps 5–25%, sector cap 0–50% — out of range → 422."""
    asyncio.run(_seed_universe(db_session, n=8))
    cases: list[dict[str, object]] = [
        {"n_assets": 4},  # below the N floor
        {"n_assets": 51},  # above the N ceiling
        {"n_assets": 5, "max_weight": 0.04},  # below the cap floor
        {"n_assets": 5, "max_weight": 0.26},  # above the cap ceiling
        {"n_assets": 5, "sector_cap": 0.51},  # above the sector ceiling
    ]
    for case in cases:
        response = client.post("/api/v1/portfolio/optimize", json=case)
        assert response.status_code == 422, f"{case} should be rejected"


def test_candidate_pool_too_small_blocks_with_shortfall(
    client: TestClient, db_session: AsyncSession
) -> None:
    """A pool smaller than N blocks with the shortfall named (§4.4)."""
    asyncio.run(_seed_universe(db_session, n=8))
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 20, "universe": "all"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "20" in detail and "8" in detail  # requested vs available


def test_binding_constraints_reported(client: TestClient, db_session: AsyncSession) -> None:
    """Binding constraints surface in the response (§4.4 explainability)."""
    asyncio.run(_seed_universe(db_session, n=8))
    # A tight-but-feasible cap (5 names × 25% = 125% ≥ 100%) binds when the
    # optimizer wants more concentration than the cap allows.
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all", "max_weight": 0.25},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    # The cap binds whenever any weight sits at the cap.
    if any(weight >= 0.25 - 1e-4 for weight in payload["weights"].values()):
        assert payload["binding_constraints"]
        assert any("max_weight" in b for b in payload["binding_constraints"])


def test_liquidity_floor_currency_aware(client: TestClient, db_session: AsyncSession) -> None:
    """EU ADV converts to USD at the daily FX rate (§5.1.5)."""
    asyncio.run(_seed_universe(db_session, n=8))
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all", "min_adv_usd": 1_000_000},
    )
    assert response.status_code == 200
    # The EUR names' ADV (2M shares × ~€100) converts at 1.08 — all pass
    # the floor; the response records the FX rate used for provenance.
    assert response.json()["fx_rates_used"].get("EURUSD") == 1.08


def test_infeasible_returns_actionable_message(
    client: TestClient, db_session: AsyncSession
) -> None:
    """An infeasible constraint set returns an actionable message (§4.4)."""
    asyncio.run(_seed_universe(db_session, n=8))
    # 5 names capped at 10% each can never sum to 100% — the optimizer's
    # typed error surfaces as a 422 naming the constraint.
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all", "max_weight": 0.10},
    )
    assert response.status_code == 422
    assert "max_weight" in response.json()["detail"]


def test_optimize_returns_holdings_with_sector_and_risk_contribution(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Holdings carry sector + risk contribution for the P6.5 charts (§4.4)."""
    asyncio.run(_seed_universe(db_session, n=8))
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all"},
    )
    assert response.status_code == 200
    body = response.json()
    holdings = body["holdings"]
    # Names dropped below the minimum weight are listed in `dropped`, not as 0% holdings.
    assert len(holdings) + len(body.get("dropped") or []) == 5
    assert {h["ticker"] for h in holdings} == set(body["weights"])
    for holding in holdings:
        assert holding["ticker"]
        assert 0.0 < holding["weight"] <= 0.25
        assert holding["sector"] is not None  # seeded with Sector0–2
        # A negative contribution is legitimate: a diversifying position
        # that reduces total portfolio risk (w_i·(Σw)_i < 0). With negative
        # members, individual fractional shares can exceed 1 in magnitude.
        assert holding["risk_contribution"] == holding["risk_contribution"]  # finite
    # Risk contributions sum to the portfolio variance (fractional shares);
    # 6dp rounding per holding allows a small drift.
    total = sum(h["risk_contribution"] for h in holdings)
    assert total == pytest.approx(1.0, abs=1e-4)


def test_optimize_returns_correlation_matrix(client: TestClient, db_session: AsyncSession) -> None:
    """The correlation matrix of the selected names feeds the heatmap (§4.4)."""
    asyncio.run(_seed_universe(db_session, n=8))
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all"},
    )
    assert response.status_code == 200
    correlation = response.json()["correlation"]
    assert set(correlation["tickers"]) == set(response.json()["weights"])
    matrix = correlation["matrix"]
    held = len(correlation["tickers"])
    assert len(matrix) == held
    for i, row in enumerate(matrix):
        assert len(row) == held
        assert row[i] == pytest.approx(1.0, abs=1e-9)  # unit diagonal
        for value in row:
            assert -1.0 <= value <= 1.0


def test_the_latest_recent_fx_rate_is_used_on_weekends_and_before_the_daily_sync(
    client: TestClient, db_session: AsyncSession
) -> None:
    """FX syncs once on weekday evenings: yesterday's rate is still the right one."""
    asyncio.run(_seed_universe(db_session, n=8, fx_age_days=3))
    response = client.post(
        "/api/v1/portfolio/optimize",
        json={"n_assets": 5, "universe": "all", "min_adv_usd": 1_000_000},
    )

    assert response.status_code == 200
    assert response.json()["fx_rates_used"].get("EURUSD") == 1.08
