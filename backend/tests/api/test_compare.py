"""Compare endpoint tests (P5.6, F17, design §7.2).

``GET /compare?tickers=A,B,C`` — 2–4 tickers compared side by side with
per-metric deltas vs the group median. Five tickers → 422 with a clear
message; fewer than two → 422.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import TYPE_CHECKING

from app.db.models import Company, FundamentalsSnapshot
from app.scoring.runner import run_scoring

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession


async def _seed(session: AsyncSession) -> None:
    """Three scored companies with fundamentals."""
    session.add_all(
        [
            Company(ticker="AAPL", name="Apple", sector="Technology", currency="USD"),
            Company(ticker="MSFT", name="Microsoft", sector="Technology", currency="USD"),
            Company(ticker="GOOG", name="Alphabet", sector="Technology", currency="USD"),
        ]
    )
    await session.flush()
    payloads = {
        "AAPL": {"ticker": "AAPL", "currency": "USD", "pe_ratio": 20.0, "pb_ratio": 40.0},
        "MSFT": {"ticker": "MSFT", "currency": "USD", "pe_ratio": 30.0, "pb_ratio": 10.0},
        "GOOG": {"ticker": "GOOG", "currency": "USD", "pe_ratio": 10.0, "pb_ratio": 6.0},
    }
    for ticker, payload in payloads.items():
        session.add(
            FundamentalsSnapshot(
                ticker=ticker,
                as_of=date.today(),
                json_payload=payload,
                source="yfinance",
            )
        )
    await session.commit()
    await run_scoring(
        session,
        {
            "AAPL": {"value": 80.0, "quality": 70.0, "graham": 60.0},
            "MSFT": {"value": 70.0, "quality": 80.0, "graham": 50.0},
            "GOOG": {"value": 60.0, "quality": 60.0, "graham": 40.0},
        },
    )


def test_compare_endpoint_two_to_four_tickers(client: TestClient, db_session: AsyncSession) -> None:
    """2–4 tickers compare side by side with scores and metrics."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/compare", params={"tickers": "AAPL,MSFT,GOOG"})
    assert response.status_code == 200
    payload = response.json()

    assert payload["tickers"] == ["AAPL", "MSFT", "GOOG"]
    rows = {row["ticker"]: row for row in payload["rows"]}
    assert set(rows) == {"AAPL", "MSFT", "GOOG"}
    assert rows["AAPL"]["composite"]["score"] > 0
    assert rows["AAPL"]["pillars"]["value"] == 80.0
    metrics = {m["metric"]: m for m in rows["AAPL"]["metrics"]}
    assert metrics["pe_ratio"]["value"] == 20.0


def test_compare_rejects_five_tickers(client: TestClient, db_session: AsyncSession) -> None:
    """Five tickers → 422 with a clear message (bounded comparison)."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/compare", params={"tickers": "AAPL,MSFT,GOOG,JPM,XOM"})
    assert response.status_code == 422
    assert "2" in response.json()["detail"] and "4" in response.json()["detail"]


def test_compare_rejects_single_ticker(client: TestClient, db_session: AsyncSession) -> None:
    """One ticker is not a comparison → 422."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/compare", params={"tickers": "AAPL"})
    assert response.status_code == 422


def test_compare_delta_vs_median(client: TestClient, db_session: AsyncSession) -> None:
    """Each metric row carries the delta vs the group median."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/compare", params={"tickers": "AAPL,MSFT,GOOG"})
    assert response.status_code == 200
    rows = {row["ticker"]: row for row in response.json()["rows"]}

    aapl = {m["metric"]: m for m in rows["AAPL"]["metrics"]}
    # Group P/E values [20, 30, 10] → median 20; AAPL at the median → 0.
    assert aapl["pe_ratio"]["group_median"] == 20.0
    assert aapl["pe_ratio"]["delta"] == 0.0
    # MSFT P/E 30 vs median 20 → +10.
    msft = {m["metric"]: m for m in rows["MSFT"]["metrics"]}
    assert msft["pe_ratio"]["group_median"] == 20.0
    assert msft["pe_ratio"]["delta"] == 10.0


def test_compare_unknown_ticker_404(client: TestClient, db_session: AsyncSession) -> None:
    """An unknown ticker in the list → 404 with a generic message."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/compare", params={"tickers": "AAPL,FAKE"})
    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"
