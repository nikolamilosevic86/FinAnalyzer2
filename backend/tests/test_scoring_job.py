"""Scoring job tests (design §5.3 job 7): DB inputs → published run.

Seeds a small universe with prices, fundamentals and statements against a
real (SQLite in-memory) engine, runs the job, and checks the published
composite rows, the persisted risk metrics, and the Graham valuations.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.db.models import (
    Company,
    CompositeScore,
    FundamentalsSnapshot,
    PriceDaily,
    Statement,
    ValuationGraham,
)
from app.scoring.job import scoring_run_job
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_TODAY = date(2026, 12, 22)


async def _seed(session: AsyncSession) -> None:
    specs = [("AAA", 40.0, 10.0, 120.0), ("BBB", 80.0, 20.0, 80.0), ("CCC", 160.0, 40.0, 20.0)]
    for ticker, price, pe, net_income in specs:
        session.add(Company(ticker=ticker, name=ticker, sector="Technology", currency="USD"))
        await session.flush()
        for offset in range(60):
            day = _TODAY - timedelta(days=60 - offset)
            close = Decimal(str(price * (1 + 0.01 * ((offset % 5) - 2))))
            session.add(
                PriceDaily(
                    ticker=ticker,
                    date=day,
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=close,
                    volume=1_000_000,
                )
            )
        session.add(
            FundamentalsSnapshot(
                ticker=ticker,
                as_of=_TODAY,
                json_payload={
                    "ticker": ticker,
                    "currency": "USD",
                    "pe_ratio": pe,
                    "pb_ratio": pe / 3,
                    "eps_ttm": price / pe,
                    "dividend_yield": 0.01,
                },
                source="yfinance",
            )
        )
        for period, end, scale in (("FY2025", "2025-12-31", 1.0), ("FY2024", "2024-12-31", 0.9)):
            session.add(
                Statement(
                    ticker=ticker,
                    period=period,
                    period_end=date.fromisoformat(end),
                    stmt_type="income",
                    json_payload={
                        "ticker": ticker,
                        "period": period,
                        "period_end": end,
                        "stmt_type": "income",
                        "values": {
                            "NetIncomeLoss": net_income * scale,
                            "Revenues": 800.0 * scale,
                        },
                    },
                    source="edgar",
                    filed_at=datetime(2026, 2, 1, tzinfo=UTC),
                )
            )
            session.add(
                Statement(
                    ticker=ticker,
                    period=period,
                    period_end=date.fromisoformat(end),
                    stmt_type="balance",
                    json_payload={
                        "ticker": ticker,
                        "period": period,
                        "period_end": end,
                        "stmt_type": "balance",
                        "values": {"Assets": 1000.0, "StockholdersEquity": 500.0},
                    },
                    source="edgar",
                    filed_at=datetime(2026, 2, 1, tzinfo=UTC),
                )
            )
    await session.commit()


async def test_scoring_job_publishes_run_from_stored_inputs(db_session: AsyncSession) -> None:
    """Stored prices + fundamentals + statements → a published, ranked run."""
    await _seed(db_session)

    detail = await scoring_run_job(db_session)

    assert detail["published"] is True
    assert detail["scored"] == 3
    rows = (await db_session.execute(select(CompositeScore))).scalars().all()
    ranks = {row.ticker: row.rank for row in rows}
    assert ranks["AAA"] == 1  # cheapest, most profitable
    assert ranks["CCC"] == 3


async def test_scoring_job_persists_risk_metrics(db_session: AsyncSession) -> None:
    """Annualized volatility and dividend yield land on the composite rows."""
    await _seed(db_session)

    await scoring_run_job(db_session)

    row = (
        await db_session.execute(select(CompositeScore).where(CompositeScore.ticker == "AAA"))
    ).scalar_one()
    assert row.annualized_vol is not None and float(row.annualized_vol) > 0
    assert row.dividend_yield is not None and float(row.dividend_yield) == 0.01


async def test_scoring_job_writes_graham_valuations(db_session: AsyncSession) -> None:
    """Each Graham-scored name gets a valuation_graham row with its raw inputs."""
    await _seed(db_session)

    await scoring_run_job(db_session)
    await scoring_run_job(db_session)  # idempotent per (ticker, as_of)

    rows = (await db_session.execute(select(ValuationGraham))).scalars().all()
    assert {row.ticker for row in rows} == {"AAA", "BBB", "CCC"}
    aaa = next(row for row in rows if row.ticker == "AAA")
    assert aaa.intrinsic_v is not None and aaa.price is not None


async def test_scoring_job_without_data_does_not_publish(db_session: AsyncSession) -> None:
    """Companies without any inputs publish nothing (no fabricated scores)."""
    db_session.add(Company(ticker="EMPTY", name="Empty", currency="USD"))
    await db_session.commit()

    detail = await scoring_run_job(db_session)

    assert detail["published"] is False
    assert (await db_session.execute(select(CompositeScore))).first() is None


async def test_analyst_revision_history_is_one_snapshot_per_month(
    db_session: AsyncSession,
) -> None:
    """Daily syncs store one row a day; the 3-month trend needs monthly spacing."""
    from app.db.models import AnalystData
    from app.scoring.job import _analyst_inputs

    db_session.add(Company(ticker="AAA", name="AAA", currency="USD"))
    for days_ago in range(0, 100):
        bullish = 10 if days_ago >= 85 else 20  # the upgrade happened ~3 months ago
        db_session.add(
            AnalystData(
                ticker="AAA",
                as_of=_TODAY - timedelta(days=days_ago),
                mean_target=Decimal("100"),
                analyst_count=30,
                distribution_json={"strong_buy": 0, "buy": bullish, "hold": 30 - bullish},
                source="yahoo_quote",
            )
        )
    await db_session.commit()

    inputs = (await _analyst_inputs(db_session, _TODAY - timedelta(days=120)))["AAA"]

    assert len(inputs.distribution_history) == 4  # now, −1, −2, −3 months
    assert inputs.distribution_history[0]["buy"] == 20
    assert inputs.distribution_history[3]["buy"] == 10


def test_provider_sector_names_are_normalised_to_gics() -> None:
    """EU names carry Yahoo sectors; banks must still get the Financials metric set."""
    from app.scoring.job import gics_sector

    assert gics_sector("Financial Services") == "Financials"
    assert gics_sector("Consumer Cyclical") == "Consumer Discretionary"
    assert gics_sector("Consumer Defensive") == "Consumer Staples"
    assert gics_sector("Technology") == "Information Technology"
    assert gics_sector("Basic Materials") == "Materials"
    assert gics_sector("Healthcare") == "Health Care"
    assert gics_sector("Communication Services") == "Communication Services"
    assert gics_sector("Financials") == "Financials"
    assert gics_sector(None) is None
