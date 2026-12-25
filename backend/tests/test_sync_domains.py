"""Analyst/executives/calendar/FX/bond-yield sync tests (P1.4).

Per-domain upsert + validation; bond yields stored for the Graham
baseline (§6.6); FX rates upserted daily.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from app.db.models import AnalystData, BondYield, Company, EarningsCalendar, Executive
from app.sync.domains import (
    DomainValidationError,
    sync_analyst_data,
    sync_bond_yields,
    sync_calendar,
    sync_executives,
    sync_fx_rates,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class StubAnalystProvider:
    name = "stub-analyst"

    def __init__(self, payloads: dict[str, dict[str, Any] | Exception]) -> None:
        self._payloads = payloads

    async def get_analyst_data(self, ticker: str) -> dict[str, Any]:
        payload = self._payloads[ticker]
        if isinstance(payload, Exception):
            raise payload
        return payload


class StubOfficerProvider:
    name = "stub-officers"

    def __init__(self, officers: dict[str, list[dict[str, Any]]]) -> None:
        self._officers = officers

    async def get_officers(self, ticker: str) -> list[dict[str, Any]]:
        return self._officers.get(ticker, [])


class StubCalendarProvider:
    name = "stub-calendar"

    def __init__(self, events: dict[str, dict[str, Any] | Exception]) -> None:
        self._events = events

    async def get_calendar(self, ticker: str) -> dict[str, Any]:
        event = self._events[ticker]
        if isinstance(event, Exception):
            raise event
        return event


class StubFxProvider:
    name = "stub-fx"

    def __init__(self, rates: dict[str, Decimal]) -> None:
        self._rates = rates

    async def get_fx_rates(self, pairs: list[str]) -> dict[str, Decimal]:
        return {pair: self._rates[pair] for pair in pairs if pair in self._rates}


class StubBondProvider:
    name = "stub-bond"

    def __init__(self, observations: list[dict[str, Any]]) -> None:
        self._observations = observations

    async def get_bond_yields(self, series: str) -> list[dict[str, Any]]:
        return self._observations


async def _seed_companies(session: AsyncSession, tickers: list[str]) -> None:
    for ticker in tickers:
        session.add(Company(ticker=ticker, name=ticker, currency="USD"))
    await session.commit()


async def test_analyst_data_upserted(db_session: AsyncSession) -> None:
    """Analyst consensus + distribution land as one row per ticker/day."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubAnalystProvider(
        {
            "AAPL": {
                "ticker": "AAPL",
                "distribution": {
                    "strong_buy": 12,
                    "buy": 20,
                    "hold": 8,
                    "sell": 1,
                    "strong_sell": 0,
                },
                "mean_target": 250.0,
                "analyst_count": 41,
                "source": "stub-analyst",
            }
        }
    )
    result = await sync_analyst_data(db_session, provider, ["AAPL"])

    assert result.succeeded == ["AAPL"]
    row = (await db_session.execute(select(AnalystData))).scalars().one()
    assert row.ticker == "AAPL"
    assert row.as_of == date.today()
    assert row.distribution_json is not None
    assert row.distribution_json["buy"] == 20
    assert row.mean_target == Decimal("250.0")


async def test_analyst_data_rejects_bad_distribution(db_session: AsyncSession) -> None:
    """A non-numeric distribution entry is rejected with a typed error."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubAnalystProvider({"AAPL": {"ticker": "AAPL", "distribution": {"buy": "many"}}})
    result = await sync_analyst_data(db_session, provider, ["AAPL"])

    assert result.succeeded == []
    assert "distribution" in result.failed["AAPL"]


async def test_analyst_data_idempotent(db_session: AsyncSession) -> None:
    """Re-running the analyst sync updates rather than duplicates."""
    await _seed_companies(db_session, ["AAPL"])
    payload = {"ticker": "AAPL", "distribution": {"buy": 5}, "source": "stub-analyst"}
    provider = StubAnalystProvider({"AAPL": payload})
    await sync_analyst_data(db_session, provider, ["AAPL"])
    payload["distribution"] = {"buy": 9}
    await sync_analyst_data(db_session, provider, ["AAPL"])

    count = await db_session.scalar(select(func.count()).select_from(AnalystData))
    assert count == 1
    row = (await db_session.execute(select(AnalystData))).scalars().one()
    assert row.distribution_json == {"buy": 9}


async def test_executives_upserted(db_session: AsyncSession) -> None:
    """Officers land as executive rows."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubOfficerProvider(
        {
            "AAPL": [
                {"name": "Tim Cook", "title": "CEO", "age": 64},
                {"name": "Kevan Parekh", "title": "CFO"},
            ]
        }
    )
    result = await sync_executives(db_session, provider, ["AAPL"])

    assert result.succeeded == ["AAPL"]
    rows = (await db_session.execute(select(Executive))).scalars().all()
    assert len(rows) == 2
    assert any(row.name == "Tim Cook" and row.title == "CEO" for row in rows)


async def test_executives_replaced_not_duplicated(db_session: AsyncSession) -> None:
    """Re-sync replaces the officer set (no stale rows, no duplicates)."""
    await _seed_companies(db_session, ["AAPL"])
    provider1 = StubOfficerProvider({"AAPL": [{"name": "Old CFO", "title": "CFO"}]})
    await sync_executives(db_session, provider1, ["AAPL"])
    provider2 = StubOfficerProvider(
        {"AAPL": [{"name": "Tim Cook", "title": "CEO"}, {"name": "Kevan Parekh", "title": "CFO"}]}
    )
    await sync_executives(db_session, provider2, ["AAPL"])

    rows = (await db_session.execute(select(Executive))).scalars().all()
    assert {row.name for row in rows} == {"Tim Cook", "Kevan Parekh"}


async def test_calendar_upserted(db_session: AsyncSession) -> None:
    """Earnings events land with date and estimates."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubCalendarProvider(
        {
            "AAPL": {
                "ticker": "AAPL",
                "earnings_date": "2027-01-28",
                "eps_estimate": 2.35,
                "revenue_estimate": 124_000_000_000,
                "hour": "amc",
            }
        }
    )
    result = await sync_calendar(db_session, provider, ["AAPL"])

    assert result.succeeded == ["AAPL"]
    row = (await db_session.execute(select(EarningsCalendar))).scalars().one()
    assert row.earnings_date == date(2027, 1, 28)
    assert row.eps_estimate == Decimal("2.35")
    assert row.hour == "amc"


async def test_calendar_rejects_missing_date(db_session: AsyncSession) -> None:
    """An event without a date is rejected with a typed error."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubCalendarProvider({"AAPL": {"ticker": "AAPL"}})
    result = await sync_calendar(db_session, provider, ["AAPL"])

    assert result.succeeded == []
    assert "earnings_date" in result.failed["AAPL"]


async def test_fx_rates_daily_upsert(db_session: AsyncSession) -> None:
    """FX rates land per pair for today and are idempotent."""
    provider = StubFxProvider({"EURUSD": Decimal("1.0842")})
    result = await sync_fx_rates(db_session, provider, ["EURUSD"])
    assert result.succeeded == ["EURUSD"]

    # Re-run with a changed rate: updated, not duplicated.
    provider2 = StubFxProvider({"EURUSD": Decimal("1.0900")})
    await sync_fx_rates(db_session, provider2, ["EURUSD"])

    from app.db.models import FxRate

    rows = (await db_session.execute(select(FxRate))).scalars().all()
    assert len(rows) == 1
    assert rows[0].rate == Decimal("1.0900")


async def test_bond_yield_series_stored_for_graham(db_session: AsyncSession) -> None:
    """FRED AAA observations land for the Graham bond-yield baseline."""
    provider = StubBondProvider(
        [
            {"date": "2026-12-18", "value": 4.82},
            {"date": "2026-12-19", "value": 4.79},
        ]
    )
    result = await sync_bond_yields(db_session, provider, "AAA")

    assert result.succeeded
    rows = (await db_session.execute(select(BondYield))).scalars().all()
    assert len(rows) == 2
    assert all(row.series == "AAA" for row in rows)
    latest = max(rows, key=lambda row: row.date)
    assert latest.value == Decimal("4.79")


async def test_bond_yield_idempotent(db_session: AsyncSession) -> None:
    """Re-running the bond-yield sync does not duplicate observations."""
    provider = StubBondProvider([{"date": "2026-12-18", "value": 4.82}])
    await sync_bond_yields(db_session, provider, "AAA")
    await sync_bond_yields(db_session, provider, "AAA")

    count = await db_session.scalar(select(func.count()).select_from(BondYield))
    assert count == 1


def test_domain_validation_error_is_typed() -> None:
    """DomainValidationError is a distinct typed failure."""
    with pytest.raises(DomainValidationError):
        raise DomainValidationError("bad payload")


async def test_malformed_bond_observations_are_skipped_not_fatal(
    db_session: AsyncSession,
) -> None:
    provider = StubBondProvider(
        [
            {"date": "2026-12-18", "value": 4.82},
            {"date": "not-a-date", "value": 4.80},
            {"date": "2026-12-19", "value": "n/a"},
            {"value": 4.7},
            {"date": "2026-12-20", "value": float("nan")},
        ]
    )

    result = await sync_bond_yields(db_session, provider, "AAA")

    assert result.succeeded == ["AAA"]
    rows = (await db_session.execute(select(BondYield))).scalars().all()
    assert [str(row.date) for row in rows] == ["2026-12-18"]


async def test_analyst_sync_stores_a_consensus_label_from_the_distribution(
    db_session: AsyncSession,
) -> None:
    """The company page shows the consensus label; it is derived when the provider has none."""
    await _seed_companies(db_session, ["AAPL", "HOLDY"])
    provider = StubAnalystProvider(
        {
            "AAPL": {
                "ticker": "AAPL",
                "distribution": {
                    "strong_buy": 12,
                    "buy": 20,
                    "hold": 8,
                    "sell": 1,
                    "strong_sell": 0,
                },
            },
            "HOLDY": {
                "ticker": "HOLDY",
                "distribution": {
                    "strong_buy": 0,
                    "buy": 2,
                    "hold": 10,
                    "sell": 2,
                    "strong_sell": 1,
                },
            },
        }
    )

    await sync_analyst_data(db_session, provider, ["AAPL", "HOLDY"])
    rows = {r.ticker: r for r in (await db_session.execute(select(AnalystData))).scalars()}

    assert rows["AAPL"].consensus == "buy"
    assert rows["HOLDY"].consensus == "hold"
