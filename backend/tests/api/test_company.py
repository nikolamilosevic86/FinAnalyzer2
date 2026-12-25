"""Company profile + fundamentals API tests (P5.1, design §7.2).

``GET /company/{ticker}`` — profile, price meta, and fundamentals with
sector-median comparison. Unknown tickers → 404 with a generic message
(no internals leaked); missing metrics are N/A with reason, never 0
(§4.3 data-gap rules).
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from app.db.models import Company, FundamentalsSnapshot, PriceDaily

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession


async def _seed_companies(session: AsyncSession) -> None:
    """Four companies across two sectors (three Technology peers)."""
    session.add_all(
        [
            Company(
                ticker="AAPL",
                name="Apple",
                sector="Technology",
                industry="Consumer Electronics",
                currency="USD",
                exchange="NASDAQ",
                is_sp500=True,
            ),
            Company(
                ticker="MSFT",
                name="Microsoft",
                sector="Technology",
                currency="USD",
                is_sp500=True,
            ),
            Company(
                ticker="GOOG",
                name="Alphabet",
                sector="Technology",
                currency="USD",
                is_sp500=True,
            ),
            Company(
                ticker="JPM",
                name="JPMorgan",
                sector="Financials",
                currency="USD",
                is_sp500=True,
            ),
        ]
    )
    await session.commit()


async def _seed_fundamentals(session: AsyncSession) -> None:
    """Latest-day fundamentals snapshots; AAPL deliberately lacks ps_ratio."""
    payloads = {
        "AAPL": {
            "ticker": "AAPL",
            "currency": "USD",
            "pe_ratio": 20.0,
            "pb_ratio": 40.0,
            "market_cap": 3_000_000_000_000,
        },
        "MSFT": {
            "ticker": "MSFT",
            "currency": "USD",
            "pe_ratio": 30.0,
            "pb_ratio": 10.0,
            "ps_ratio": 12.0,
            "market_cap": 2_500_000_000_000,
        },
        "GOOG": {
            "ticker": "GOOG",
            "currency": "USD",
            "pe_ratio": 10.0,
            "pb_ratio": 6.0,
            "ps_ratio": 6.0,
            "market_cap": 1_500_000_000_000,
        },
        "JPM": {
            "ticker": "JPM",
            "currency": "USD",
            "pe_ratio": 12.0,
            "pb_ratio": 1.5,
            "ps_ratio": 3.0,
            "market_cap": 500_000_000_000,
        },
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


async def _seed_prices(session: AsyncSession) -> None:
    """Five days of AAPL bars: close 102, high 105, low 99."""
    base = date.today()
    for offset in range(5):
        session.add(
            PriceDaily(
                ticker="AAPL",
                date=base - timedelta(days=offset),
                open=Decimal("100"),
                high=Decimal("105"),
                low=Decimal("99"),
                close=Decimal("102"),
                adj_close=Decimal("102"),
                volume=1_000_000,
            )
        )
    await session.commit()


# ---------------------------------------------------------------------------
# Ticker validation
# ---------------------------------------------------------------------------


def test_company_endpoint_validates_ticker_against_universe(
    client: TestClient, db_session: AsyncSession
) -> None:
    """An unknown ticker → 404 with a generic message (no internals)."""
    asyncio.run(_seed_companies(db_session))
    response = client.get("/api/v1/company/FAKE")
    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"


def test_company_endpoint_rejects_inactive_ticker(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Delisted (inactive) companies are not served (§4.2)."""
    asyncio.run(_seed_companies(db_session))

    async def deactivate() -> None:
        row = await db_session.get(Company, "GOOG")
        assert row is not None
        row.active = False
        await db_session.commit()

    asyncio.run(deactivate())
    response = client.get("/api/v1/company/GOOG")
    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"


# ---------------------------------------------------------------------------
# Profile + price meta
# ---------------------------------------------------------------------------


def test_company_endpoint_returns_profile_and_price_meta(
    client: TestClient, db_session: AsyncSession
) -> None:
    """The happy path carries profile fields and price metadata."""
    asyncio.run(_seed_companies(db_session))
    asyncio.run(_seed_prices(db_session))
    response = client.get("/api/v1/company/AAPL")
    assert response.status_code == 200
    payload = response.json()

    profile = payload["profile"]
    assert profile["ticker"] == "AAPL"
    assert profile["name"] == "Apple"
    assert profile["sector"] == "Technology"
    assert profile["industry"] == "Consumer Electronics"
    assert profile["currency"] == "USD"
    assert profile["is_sp500"] is True

    price = payload["price"]
    assert price["close"] == 102.0
    assert price["week_52_high"] == 105.0
    assert price["week_52_low"] == 99.0
    assert price["as_of"] == date.today().isoformat()
    assert price["reason"] is None


# ---------------------------------------------------------------------------
# Fundamentals + sector-median comparison
# ---------------------------------------------------------------------------


def test_fundamentals_include_sector_median_comparison(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Sector medians come from same-sector peers only; deltas are exact."""
    asyncio.run(_seed_companies(db_session))
    asyncio.run(_seed_fundamentals(db_session))
    response = client.get("/api/v1/company/AAPL")
    assert response.status_code == 200
    metrics = {m["metric"]: m for m in response.json()["fundamentals"]}

    pe = metrics["pe_ratio"]
    assert pe["value"] == 20.0
    assert pe["sector_median"] == 20.0  # median(20, 30, 10) — Technology only
    assert pe["delta"] == 0.0
    assert pe["delta_pct"] == 0.0

    pb = metrics["pb_ratio"]
    assert pb["value"] == 40.0
    assert pb["sector_median"] == 10.0  # median(40, 10, 6)
    assert pb["delta"] == 30.0
    assert pb["delta_pct"] == 3.0  # (40 − 10) / 10

    # JPM (Financials) never enters the Technology cross-section.
    assert metrics["market_cap"]["sector_median"] == 2_500_000_000_000


def test_na_with_reason_for_missing_metrics(client: TestClient, db_session: AsyncSession) -> None:
    """Metrics absent from the payload are N/A with reason — never 0."""
    asyncio.run(_seed_companies(db_session))
    asyncio.run(_seed_fundamentals(db_session))
    response = client.get("/api/v1/company/AAPL")
    assert response.status_code == 200
    metrics = {m["metric"]: m for m in response.json()["fundamentals"]}

    ps = metrics["ps_ratio"]  # absent from AAPL's payload
    assert ps["value"] is None
    assert ps["sector_median"] == 9.0  # median(12, 6) — peers still compared
    assert ps["delta"] is None
    assert ps["reason"]


def test_company_without_data_returns_na_with_reasons(
    client: TestClient, db_session: AsyncSession
) -> None:
    """No prices and no fundamentals → every metric N/A with a reason."""
    asyncio.run(_seed_companies(db_session))
    response = client.get("/api/v1/company/JPM")
    assert response.status_code == 200
    payload = response.json()

    assert payload["price"]["close"] is None
    assert payload["price"]["reason"]
    assert payload["fundamentals_as_of"] is None
    assert payload["fundamentals"]
    assert all(
        m["value"] is None and m["reason"] and m["sector_median"] is None
        for m in payload["fundamentals"]
    )


def test_company_without_sector_has_no_median_comparison(
    client: TestClient, db_session: AsyncSession
) -> None:
    """A company with no sector gets N/A medians with a reason."""
    asyncio.run(_seed_companies(db_session))

    async def clear_sector() -> None:
        row = await db_session.get(Company, "JPM")
        assert row is not None
        row.sector = None
        await db_session.commit()

    asyncio.run(clear_sector())
    asyncio.run(_seed_fundamentals(db_session))
    response = client.get("/api/v1/company/JPM")
    assert response.status_code == 200
    metrics = {m["metric"]: m for m in response.json()["fundamentals"]}
    pe = metrics["pe_ratio"]
    assert pe["value"] == 12.0
    assert pe["sector_median"] is None
    assert pe["reason"]


def test_price_meta_works_when_the_latest_bar_is_a_leap_day(
    client: TestClient, db_session: AsyncSession
) -> None:
    """A Feb 29 latest bar must not crash the 52-week band (no Feb 29 a year earlier)."""

    async def seed() -> None:
        await _seed_companies(db_session)
        db_session.add(
            PriceDaily(
                ticker="AAPL",
                date=date(2028, 2, 29),
                open=Decimal("100"),
                high=Decimal("105"),
                low=Decimal("99"),
                close=Decimal("102"),
                adj_close=Decimal("102"),
                volume=1,
            )
        )
        await db_session.commit()

    asyncio.run(seed())
    response = client.get("/api/v1/company/AAPL")

    assert response.status_code == 200


def test_a_zero_sector_median_is_still_a_median(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Most tech names pay no dividend: a 0 median is real data, not 'no peer data'."""

    async def seed() -> None:
        await _seed_companies(db_session)
        for ticker, value in (("AAPL", 0.01), ("MSFT", 0.0), ("GOOG", 0.0)):
            db_session.add(
                FundamentalsSnapshot(
                    ticker=ticker,
                    as_of=date.today(),
                    json_payload={
                        "dividend_yield": value,
                        "pe_ratio": -5.0 if ticker != "AAPL" else 10.0,
                    },
                    source="yfinance",
                )
            )
        await db_session.commit()

    asyncio.run(seed())
    grid = {m["metric"]: m for m in client.get("/api/v1/company/AAPL").json()["fundamentals"]}

    assert grid["dividend_yield"]["sector_median"] == 0.0
    assert grid["dividend_yield"]["delta_pct"] is None  # % of zero is undefined
    # A negative median would flip the sign of a percentage: reported as N/A.
    assert grid["pe_ratio"]["delta_pct"] is None
