"""Company financials endpoint tests (``GET /company/{ticker}/financials``).

Statement rows (one per period × stmt_type) are merged per fiscal period,
returned newest-first (max five), with derived margins and ROE. Also a
regression test that derived fundamentals surface on ``GET /company/{ticker}``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pytest
from app.db.models import Company, PriceDaily, Statement

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession

_FILED_AT = datetime(2026, 2, 1, tzinfo=UTC)


def _statement(
    ticker: str, period: str, end: str, stmt_type: str, values: dict[str, Any]
) -> Statement:
    return Statement(
        ticker=ticker,
        period=period,
        period_end=date.fromisoformat(end),
        stmt_type=stmt_type,
        json_payload={
            "ticker": ticker,
            "period": period,
            "period_end": end,
            "stmt_type": stmt_type,
            "values": values,
        },
        source="edgar",
        filed_at=_FILED_AT,
    )


async def _seed(session: AsyncSession, years: int = 2) -> None:
    session.add_all(
        [
            Company(ticker="AAPL", name="Apple", sector="Technology", currency="USD"),
            Company(ticker="JPM", name="JPMorgan", sector="Financials", currency="USD"),
        ]
    )
    for index in range(years):
        year = 2025 - index
        period, end = f"FY{year}", f"{year}-09-30"
        revenue = 1000.0 - 100.0 * index
        session.add_all(
            [
                _statement(
                    "AAPL",
                    period,
                    end,
                    "income",
                    {
                        "Revenues": revenue,
                        "GrossProfit": revenue * 0.4,
                        "OperatingIncomeLoss": revenue * 0.3,
                        "NetIncomeLoss": revenue * 0.25,
                        "EarningsPerShareDiluted": 6.5,
                    },
                ),
                _statement(
                    "AAPL",
                    period,
                    end,
                    "balance",
                    {
                        "Assets": 3000.0,
                        "Liabilities": 2000.0,
                        "StockholdersEquity": 1000.0,
                        "CommonStockSharesOutstanding": 100.0,
                    },
                ),
                _statement(
                    "AAPL",
                    period,
                    end,
                    "cashflow",
                    {"NetCashProvidedByUsedInOperatingActivities": 300.0},
                ),
            ]
        )
    await session.commit()


def test_financials_merges_statement_types_per_period_newest_first(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Income/balance/cashflow rows of one period merge into one entry."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/aapl/financials")
    assert response.status_code == 200
    body = response.json()

    assert body["ticker"] == "AAPL"
    assert body["currency"] == "USD"
    assert body["source"] == "edgar"
    assert body["reason"] is None
    assert [p["period"] for p in body["periods"]] == ["FY2025", "FY2024"]
    latest = body["periods"][0]
    assert latest == {
        "period": "FY2025",
        "period_end": "2025-09-30",
        "filed_at": _FILED_AT.isoformat(),
        "revenue": 1000.0,
        "gross_profit": 400.0,
        "operating_income": 300.0,
        "net_income": 250.0,
        "eps_diluted": 6.5,
        "operating_cash_flow": 300.0,
        "total_assets": 3000.0,
        "total_liabilities": 2000.0,
        "stockholders_equity": 1000.0,
        "shares_outstanding": 100.0,
        "gross_margin": pytest.approx(0.4),
        "operating_margin": pytest.approx(0.3),
        "net_margin": pytest.approx(0.25),
        "roe": pytest.approx(0.25),
    }


def test_financials_caps_at_five_periods(client: TestClient, db_session: AsyncSession) -> None:
    """At most five fiscal periods are returned (the newest)."""
    asyncio.run(_seed(db_session, years=7))
    periods = client.get("/api/v1/company/AAPL/financials").json()["periods"]
    assert [p["period"] for p in periods] == ["FY2025", "FY2024", "FY2023", "FY2022", "FY2021"]


def test_financials_revenue_falls_back_to_contract_revenue_concept(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Filers without ``Revenues`` report ASC 606 contract revenue instead."""

    async def seed() -> None:
        db_session.add(Company(ticker="AAPL", name="Apple", currency="USD"))
        db_session.add(
            _statement(
                "AAPL",
                "FY2025",
                "2025-09-30",
                "income",
                {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": 500.0,
                    "NetIncomeLoss": 50.0,
                },
            )
        )
        await db_session.commit()

    asyncio.run(seed())
    period = client.get("/api/v1/company/AAPL/financials").json()["periods"][0]
    assert period["revenue"] == 500.0
    assert period["net_margin"] == pytest.approx(0.1)
    assert period["gross_profit"] is None
    assert period["gross_margin"] is None
    assert period["roe"] is None


def test_financials_margins_none_without_positive_revenue_or_equity(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Margins need revenue > 0 and ROE needs equity > 0 — else None, never 0."""

    async def seed() -> None:
        db_session.add(Company(ticker="AAPL", name="Apple", currency="USD"))
        db_session.add_all(
            [
                _statement(
                    "AAPL",
                    "FY2025",
                    "2025-09-30",
                    "income",
                    {"Revenues": 0.0, "GrossProfit": 10.0, "NetIncomeLoss": 5.0},
                ),
                _statement(
                    "AAPL", "FY2025", "2025-09-30", "balance", {"StockholdersEquity": -100.0}
                ),
            ]
        )
        await db_session.commit()

    asyncio.run(seed())
    period = client.get("/api/v1/company/AAPL/financials").json()["periods"][0]
    assert period["gross_margin"] is None
    assert period["operating_margin"] is None
    assert period["net_margin"] is None
    assert period["roe"] is None


def test_financials_empty_reports_reason(client: TestClient, db_session: AsyncSession) -> None:
    """A known company without statements → empty periods with a reason."""
    asyncio.run(_seed(db_session))
    body = client.get("/api/v1/company/JPM/financials").json()
    assert body == {
        "ticker": "JPM",
        "currency": "USD",
        "source": None,
        "periods": [],
        "reason": "no statements synced yet",
    }


def test_financials_unknown_ticker_404(client: TestClient, db_session: AsyncSession) -> None:
    """Unknown tickers → 404 with the generic message."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/FAKE/financials")
    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"


def test_company_endpoint_surfaces_derived_fundamentals(
    client: TestClient, db_session: AsyncSession
) -> None:
    """After deriving, GET /company/{ticker} shows pe_ratio from the derived snapshot."""
    from app.sync.derived_fundamentals import derive_fundamentals

    async def seed_and_derive() -> None:
        await _seed(db_session)
        for offset in range(3):
            db_session.add(
                PriceDaily(
                    ticker="AAPL",
                    date=date.today() - timedelta(days=offset),
                    open=Decimal("130"),
                    high=Decimal("131"),
                    low=Decimal("129"),
                    close=Decimal("130"),
                    adj_close=Decimal("129.5"),
                    volume=1000,
                )
            )
        await db_session.commit()
        await derive_fundamentals(db_session, ["AAPL"])

    asyncio.run(seed_and_derive())
    body = client.get("/api/v1/company/AAPL").json()
    assert body["fundamentals_as_of"] == date.today().isoformat()
    metrics = {m["metric"]: m for m in body["fundamentals"]}
    assert metrics["pe_ratio"]["value"] == pytest.approx(20.0)
    assert metrics["pe_ratio"]["sector_median"] == pytest.approx(20.0)
    assert metrics["market_cap"]["value"] == pytest.approx(13000.0)
