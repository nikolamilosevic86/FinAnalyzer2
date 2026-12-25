"""ML history store tests: monthly prices, splits and first-reported facts round-trip.

Real SQLite engine (no DB mocks). Loading falls back to the restated statement store
and to daily prices when the clean history is missing; such tickers can be scored
but never trained on.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from app.db.models import Company, MlFundamental, PriceDaily, Statement
from app.ml.history import (
    load_ticker_data,
    stale_history_tickers,
    store_first_reported_facts,
    store_monthly_history,
    sync_ml_history,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


def _history(months: int = 3, close: float = 10.0) -> dict[str, Any]:
    return {
        "bars": [
            {
                "month": date(2020, m + 1, 1),
                "close": close + m,
                "adj_close": close + m - 0.5,
                "high": close + m + 1,
                "dividend": 0.1 if m == 1 else 0.0,
            }
            for m in range(months)
        ],
        "splits": [{"date": date(2020, 2, 10), "ratio": 2.0}],
    }


def _fact(concept: str, end: date, value: float, filed: date) -> dict[str, Any]:
    return {"concept": concept, "period_end": end, "value": value, "filed_on": filed}


async def _company(session: AsyncSession, ticker: str = "AAA", **fields: Any) -> None:
    session.add(Company(ticker=ticker, name=ticker, currency="USD", **fields))
    await session.commit()


async def test_monthly_history_and_facts_round_trip(db_session: AsyncSession) -> None:
    await _company(db_session, sp500_added=date(2015, 3, 1))
    await store_monthly_history(db_session, "AAA", _history())
    await store_first_reported_facts(
        db_session, "AAA", [_fact("revenue", date(2019, 12, 31), 1_000.0, date(2020, 2, 1))]
    )
    await db_session.commit()

    (data,) = await load_ticker_data(db_session, ["AAA"])

    assert [bar.close for bar in data.bars] == [10.0, 11.0, 12.0]
    assert data.bars[1].dividend == 0.1
    assert data.splits[0].ratio == 2.0
    assert data.facts[0].concept == "revenue"
    assert data.facts[0].filed_on == date(2020, 2, 1)
    assert data.sp500_added == date(2015, 3, 1)
    assert data.clean_history is True


async def test_storing_again_replaces_the_previous_history(db_session: AsyncSession) -> None:
    await _company(db_session)
    await store_monthly_history(db_session, "AAA", _history(months=3))
    await store_monthly_history(db_session, "AAA", _history(months=2, close=20.0))
    await store_first_reported_facts(
        db_session, "AAA", [_fact("revenue", date(2019, 12, 31), 1.0, date(2020, 2, 1))]
    )
    await store_first_reported_facts(
        db_session, "AAA", [_fact("revenue", date(2019, 12, 31), 2.0, date(2020, 2, 1))]
    )
    await db_session.commit()

    (data,) = await load_ticker_data(db_session, ["AAA"])

    assert [bar.close for bar in data.bars] == [20.0, 21.0]
    assert [fact.value for fact in data.facts] == [2.0]


async def test_untrusted_rows_are_dropped(db_session: AsyncSession) -> None:
    await _company(db_session)
    history = _history()
    history["bars"][0]["close"] = float("nan")
    history["bars"][1]["adj_close"] = -1.0
    await store_monthly_history(db_session, "AAA", history)
    await store_first_reported_facts(
        db_session, "AAA", [_fact("revenue", date(2019, 12, 31), float("inf"), date(2020, 2, 1))]
    )
    await db_session.commit()

    (data,) = await load_ticker_data(db_session, ["AAA"])

    assert [bar.month for bar in data.bars] == [date(2020, 3, 1)]
    assert data.facts == []


async def test_without_clean_facts_the_statement_store_is_used_but_not_trained_on(
    db_session: AsyncSession,
) -> None:
    await _company(db_session, "SAP.DE")
    db_session.add(
        Statement(
            ticker="SAP.DE",
            period="FY2023",
            period_end=date(2023, 12, 31),
            stmt_type="income",
            json_payload={"values": {"Revenues": 500.0, "CommonStockSharesOutstanding": 10.0}},
            source="yahoo_statements",
            filed_at=None,
        )
    )
    await store_monthly_history(db_session, "SAP.DE", _history())
    await db_session.commit()

    (data,) = await load_ticker_data(db_session, ["SAP.DE"])

    facts = {fact.concept: fact for fact in data.facts}
    assert facts["revenue"].value == 500.0
    assert facts["wavg_shares"].value == 10.0
    # No filing date: assume the conservative 90-day lag.
    assert facts["revenue"].filed_on == date(2024, 3, 30)
    assert data.clean_history is False


async def test_daily_prices_extend_the_monthly_history(db_session: AsyncSession) -> None:
    """The nightly job scores on today's price even if the monthly download is a week old."""
    await _company(db_session)
    await store_monthly_history(db_session, "AAA", _history())
    for day, close in (
        (date(2020, 3, 20), 30.0),
        (date(2020, 4, 2), 31.0),
        (date(2020, 4, 3), 32.0),
    ):
        db_session.add(
            PriceDaily(
                ticker="AAA",
                date=day,
                open=Decimal(close),
                high=Decimal(close + 1),
                low=Decimal(close),
                close=Decimal(close),
                adj_close=Decimal(close),
                volume=1,
            )
        )
    await db_session.commit()

    (data,) = await load_ticker_data(db_session, ["AAA"])

    by_month = {bar.month: bar for bar in data.bars}
    assert by_month[date(2020, 3, 1)].close == 12.0  # an older daily bar never overrides
    assert by_month[date(2020, 4, 1)].close == 32.0
    assert by_month[date(2020, 4, 1)].high == 33.0
    assert by_month[date(2020, 4, 1)].dividend is None


class _Chart:
    async def get_monthly_history(self, ticker: str) -> dict[str, Any]:
        return _history()


class _Edgar:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def get_first_reported_facts(self, ticker: str) -> list[dict[str, Any]]:
        self.calls.append(ticker)
        return [_fact("revenue", date(2019, 12, 31), 1.0, date(2020, 2, 1))]


async def test_sync_downloads_facts_for_us_names_only(db_session: AsyncSession) -> None:
    await _company(db_session, "AAA")
    await _company(db_session, "SAP.DE")
    edgar = _Edgar()

    result = await sync_ml_history(
        db_session, ["AAA", "SAP.DE"], chart=_Chart(), edgar=edgar, eu_tickers={"SAP.DE"}
    )

    assert edgar.calls == ["AAA"]
    assert result == {"prices": 2, "facts": 1, "failed": 0}
    facts = await db_session.scalar(select(func.count()).select_from(MlFundamental))
    assert facts == 1


async def test_statement_filing_timestamp_becomes_the_fallback_filing_date(
    db_session: AsyncSession,
) -> None:
    await _company(db_session)
    db_session.add(
        Statement(
            ticker="AAA",
            period="FY2023",
            period_end=date(2023, 12, 31),
            stmt_type="balance",
            json_payload={"values": {"Assets": 5.0}},
            source="edgar",
            filed_at=datetime(2024, 2, 20, tzinfo=UTC),
        )
    )
    await store_monthly_history(db_session, "AAA", _history())
    await db_session.commit()

    (data,) = await load_ticker_data(db_session, ["AAA"])

    assert data.facts[0].filed_on == date(2024, 2, 20)


async def test_the_running_month_is_not_stored_as_a_finished_month(
    db_session: AsyncSession,
) -> None:
    """Yahoo's current-month bar is priced mid-month; daily prices fill that month instead."""
    await _company(db_session)

    await store_monthly_history(db_session, "AAA", _history(months=3), today=date(2020, 3, 15))
    await db_session.commit()

    (data,) = await load_ticker_data(db_session, ["AAA"])
    assert [bar.month for bar in data.bars] == [date(2020, 1, 1), date(2020, 2, 1)]


async def test_history_is_stale_when_missing_or_older_than_last_month(
    db_session: AsyncSession,
) -> None:
    for ticker in ("NEW", "OLD", "FRESH"):
        await _company(db_session, ticker)
    await store_monthly_history(db_session, "OLD", _history(months=3), today=date(2024, 1, 1))
    fresh = {
        "bars": [{**_history()["bars"][0], "month": date(2024, 5, 1)}],
        "splits": [],
    }
    await store_monthly_history(db_session, "FRESH", fresh, today=date(2024, 6, 3))
    await db_session.commit()

    stale = await stale_history_tickers(
        db_session, ["NEW", "OLD", "FRESH"], today=date(2024, 6, 20)
    )

    assert stale == ["NEW", "OLD"]
