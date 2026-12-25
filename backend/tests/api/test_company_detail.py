"""Prices, analysts, intrinsic-value, executives, peers API tests (P5.2).

Per-endpoint contract tests (design §7.2): bounded price ranges, analyst
distribution shape, intrinsic value with raw inputs (explainability
contract), executives with a six-month insider net, and peers carrying
composite scores.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from app.db.models import (
    AnalystData,
    Company,
    Executive,
    InsiderTx,
    PriceDaily,
    ValuationGraham,
)
from app.scoring.runner import run_scoring

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession


async def _seed(session: AsyncSession) -> None:
    """Companies, prices, analysts, Graham valuation, executives, peers."""
    session.add_all(
        [
            Company(ticker="AAPL", name="Apple", sector="Technology", currency="USD"),
            Company(ticker="MSFT", name="Microsoft", sector="Technology", currency="USD"),
            Company(ticker="GOOG", name="Alphabet", sector="Technology", currency="USD"),
            Company(ticker="JPM", name="JPMorgan", sector="Financials", currency="USD"),
        ]
    )
    base = date.today()
    for offset in range(10):
        day = base - timedelta(days=offset)
        session.add(
            PriceDaily(
                ticker="AAPL",
                date=day,
                open=Decimal("100"),
                high=Decimal("105"),
                low=Decimal("99"),
                close=Decimal("102"),
                adj_close=Decimal("102"),
                volume=1_000_000 + offset,
            )
        )
    session.add(
        AnalystData(
            ticker="AAPL",
            as_of=base,
            consensus="buy",
            mean_target=Decimal("120"),
            low_target=Decimal("90"),
            high_target=Decimal("150"),
            analyst_count=12,
            distribution_json={
                "strong_buy": 5,
                "buy": 4,
                "hold": 2,
                "sell": 1,
                "strong_sell": 0,
            },
            source="finnhub",
        )
    )
    session.add(
        ValuationGraham(
            ticker="AAPL",
            as_of=base,
            eps=Decimal("6.00"),
            growth_g=Decimal("10.00"),
            bond_yield_y=Decimal("4.40"),
            intrinsic_v=Decimal("150.00"),
            price=Decimal("102"),
            margin_of_safety=Decimal("0.32"),
            source="graham",
        )
    )
    session.add_all(
        [
            Executive(ticker="AAPL", name="Tim Cook", title="CEO", age=64, since=2011),
            Executive(ticker="AAPL", name="Luca Maestri", title="CFO", age=61, since=2014),
        ]
    )
    # Insider transactions: last 6 months net +1000 shares (buy 2000, sell 1000);
    # one 8-months-ago sell excluded from the six-month window.
    session.add_all(
        [
            InsiderTx(
                ticker="AAPL",
                person="Officer A",
                role="CEO",
                tx_type="buy",
                shares=2000,
                value=Decimal("200000"),
                tx_date=base - timedelta(days=30),
                source="edgar",
            ),
            InsiderTx(
                ticker="AAPL",
                person="Officer B",
                role="CFO",
                tx_type="sell",
                shares=1000,
                value=Decimal("100000"),
                tx_date=base - timedelta(days=90),
                source="edgar",
            ),
            InsiderTx(
                ticker="AAPL",
                person="Officer C",
                role="Director",
                tx_type="sell",
                shares=500,
                value=Decimal("50000"),
                tx_date=base - timedelta(days=240),
                source="edgar",
            ),
        ]
    )
    await session.commit()
    await run_scoring(
        session,
        {
            "AAPL": {"value": 80.0, "quality": 70.0, "graham": 60.0},
            "MSFT": {"value": 70.0, "quality": 80.0, "graham": 50.0},
            "GOOG": {"value": 60.0, "quality": 60.0, "graham": 40.0},
            "JPM": {"value": 50.0, "quality": 50.0, "graham": 30.0},
        },
    )


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------


def test_prices_range_bounded(client: TestClient, db_session: AsyncSession) -> None:
    """days= is bounded; out-of-band values → 422; valid ranges work."""
    asyncio.run(_seed(db_session))
    ok = client.get("/api/v1/company/AAPL/prices", params={"days": 365})
    assert ok.status_code == 200
    assert ok.json()["ticker"] == "AAPL"
    assert len(ok.json()["bars"]) == 10
    assert client.get("/api/v1/company/AAPL/prices", params={"days": 3650}).status_code == 200

    for bad in (0, -1, 3651, 10000):
        response = client.get("/api/v1/company/AAPL/prices", params={"days": bad})
        assert response.status_code == 422, f"days={bad} should be rejected"


def test_prices_unknown_ticker_404(client: TestClient, db_session: AsyncSession) -> None:
    """Unknown tickers → 404 with a generic message."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/FAKE/prices")
    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"


def test_prices_empty_returns_empty_bars(client: TestClient, db_session: AsyncSession) -> None:
    """A known ticker with no price rows returns an empty bar list."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/JPM/prices")
    assert response.status_code == 200
    assert response.json()["bars"] == []


# ---------------------------------------------------------------------------
# Analysts
# ---------------------------------------------------------------------------


def test_analysts_distribution_shape(client: TestClient, db_session: AsyncSession) -> None:
    """The distribution carries the five buckets and the consensus meta."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/analysts")
    assert response.status_code == 200
    payload = response.json()

    assert payload["consensus"] == "buy"
    assert payload["mean_target"] == 120.0
    assert payload["low_target"] == 90.0
    assert payload["high_target"] == 150.0
    assert payload["analyst_count"] == 12
    assert set(payload["distribution"]) == {
        "strong_buy",
        "buy",
        "hold",
        "sell",
        "strong_sell",
    }
    assert payload["distribution"]["strong_buy"] == 5


def test_analysts_without_data_is_na_with_reason(
    client: TestClient, db_session: AsyncSession
) -> None:
    """No analyst snapshot → N/A with a reason, not zeros."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/JPM/analysts")
    assert response.status_code == 200
    payload = response.json()
    assert payload["consensus"] is None
    assert payload["reason"]


# ---------------------------------------------------------------------------
# Intrinsic value
# ---------------------------------------------------------------------------


def test_intrinsic_value_returns_v_mos_and_inputs(
    client: TestClient, db_session: AsyncSession
) -> None:
    """The endpoint returns V, MoS, and every raw input (explainability)."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/intrinsic-value")
    assert response.status_code == 200
    payload = response.json()

    assert payload["intrinsic_v"] == 150.0
    assert payload["price"] == 102.0
    assert payload["margin_of_safety"] == 0.32
    assert payload["inputs"]["eps"] == 6.0
    assert payload["inputs"]["growth_g"] == 10.0
    assert payload["inputs"]["bond_yield_y"] == 4.4
    assert payload["as_of"] == date.today().isoformat()


def test_intrinsic_value_without_data_is_na_with_reason(
    client: TestClient, db_session: AsyncSession
) -> None:
    """No Graham valuation → N/A with a reason."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/JPM/intrinsic-value")
    assert response.status_code == 200
    payload = response.json()
    assert payload["intrinsic_v"] is None
    assert payload["reason"]


# ---------------------------------------------------------------------------
# Executives + insider summary
# ---------------------------------------------------------------------------


def test_executives_summary_six_month_net(client: TestClient, db_session: AsyncSession) -> None:
    """The insider net covers exactly the last six months of transactions."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/executives")
    assert response.status_code == 200
    payload = response.json()

    names = {e["name"] for e in payload["executives"]}
    assert names == {"Tim Cook", "Luca Maestri"}

    summary = payload["insider_summary"]
    assert summary["net_shares_6m"] == 1000  # +2000 buy − 1000 sell; 240d sell excluded
    assert summary["buys_6m"] == 1
    assert summary["sells_6m"] == 1


def test_executives_empty_is_na_with_reason(client: TestClient, db_session: AsyncSession) -> None:
    """No executives synced → empty list with a reason."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/JPM/executives")
    assert response.status_code == 200
    payload = response.json()
    assert payload["executives"] == []
    assert payload["reason"]


# ---------------------------------------------------------------------------
# Peers
# ---------------------------------------------------------------------------


def test_peers_include_composite_scores(client: TestClient, db_session: AsyncSession) -> None:
    """Same-sector peers carry their latest composite score and rank."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/peers")
    assert response.status_code == 200
    payload = response.json()

    tickers = {p["ticker"] for p in payload["peers"]}
    assert tickers == {"MSFT", "GOOG"}  # same sector, self excluded
    for peer in payload["peers"]:
        assert peer["score"] > 0
        assert peer["rank"] > 0
        assert peer["grade"]


def test_peers_unknown_ticker_404(client: TestClient, db_session: AsyncSession) -> None:
    """Unknown tickers → 404 with a generic message."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/FAKE/peers")
    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"
