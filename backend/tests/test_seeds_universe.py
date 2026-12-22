"""Universe seed job tests (P0.10).

The seed job upserts company rows from EDGAR (US) + European index
constituent lists, sets currency/index flags, and marks delisted tickers
inactive (never deletes — price/news history must survive).
"""

from __future__ import annotations

from typing import Any

import pytest
from app.db.models import Company
from app.ingestion.edgar import EdgarProvider
from app.seeds.universe import seed_universe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ingestion.fixtures.edgar.company_tickers import COMPANY_TICKERS


class StubEdgar(EdgarProvider):
    """EDGAR stub returning the recorded fixture without HTTP."""

    def __init__(self) -> None:
        super().__init__()

    async def get_universe(self) -> list[dict[str, Any]]:
        return [
            {
                "ticker": record["ticker"],
                "cik": str(record["cik_str"]).zfill(10),
                "name": record["title"],
                "exchange": None,
                "sector": None,
                "currency": "USD",
            }
            for record in COMPANY_TICKERS.values()
        ]


class StubEuropean:
    """European constituent source returning a fixed list."""

    @staticmethod
    async def get_constituents() -> list[dict[str, Any]]:
        return [
            {
                "ticker": "ASML",
                "name": "ASML Holding N.V.",
                "index": "eurostoxx50",
                "currency": "EUR",
            },
            {
                "ticker": "SAP",
                "name": "SAP SE",
                "index": "dax",
                "currency": "EUR",
            },
        ]


async def test_universe_seed_upserts_sp500_and_european_names(
    db_session: AsyncSession,
) -> None:
    """US names from EDGAR and European names both land as company rows."""
    count = await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean())
    rows = (await db_session.execute(select(Company))).scalars().all()
    tickers = {row.ticker for row in rows}

    assert {"NVDA", "MSFT", "AAPL", "ASML", "SAP"} <= tickers
    assert count == len(rows) == 5
    us = next(row for row in rows if row.ticker == "NVDA")
    assert us.cik == "0001045810"
    assert us.currency == "USD"


async def test_european_names_get_currency_and_index_flags(
    db_session: AsyncSession,
) -> None:
    """European rows carry their reporting currency and index membership."""
    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean())
    asml = await db_session.get(Company, "ASML")
    sap = await db_session.get(Company, "SAP")

    assert asml is not None and sap is not None
    assert asml.currency == "EUR"
    assert sap.currency == "EUR"
    assert asml.is_eurostoxx50 is True
    assert sap.is_dax is True
    assert asml.is_sp500 is False


async def test_seed_is_idempotent(db_session: AsyncSession) -> None:
    """Re-running the seed changes nothing (no duplicates, no resets)."""
    first_count = await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean())
    # Mutate a row to prove the re-run does not clobber manual state.
    nvda = await db_session.get(Company, "NVDA")
    assert nvda is not None
    nvda.sector = "Technology"

    second_count = await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean())
    rows = (await db_session.execute(select(Company))).scalars().all()

    assert second_count == first_count == 5
    assert len(rows) == 5
    nvda_after = await db_session.get(Company, "NVDA")
    assert nvda_after is not None
    assert nvda_after.sector == "Technology"  # untouched on re-seed


async def test_delisted_tickers_marked_inactive(db_session: AsyncSession) -> None:
    """Tickers absent from the refreshed source are flagged, never deleted."""
    db_session.add(
        Company(
            ticker="DEAD",
            name="Delisted Corp",
            currency="USD",
            is_sp500=True,
            active=True,
        )
    )
    await db_session.commit()

    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean())
    dead = await db_session.get(Company, "DEAD")

    assert dead is not None
    assert dead.active is False  # flagged, row survives


async def test_ticker_in_both_indexes_not_duplicated(db_session: AsyncSession) -> None:
    """A ticker in both index lists is updated, not re-inserted.

    17 DAX members are also Euro Stoxx 50 members — the second occurrence
    must merge flags into the same row (regression: PK violation).
    """

    class DualIndexSource:
        @staticmethod
        async def get_constituents() -> list[dict[str, Any]]:
            return [
                {"ticker": "SAP.DE", "name": "SAP SE", "index": "eurostoxx50", "currency": "EUR"},
                {"ticker": "SAP.DE", "name": "SAP SE", "index": "dax", "currency": "EUR"},
            ]

    await seed_universe(db_session, edgar=StubEdgar(), european=DualIndexSource())
    sap = await db_session.get(Company, "SAP.DE")

    assert sap is not None
    assert sap.is_eurostoxx50 is True
    assert sap.is_dax is True  # both flags on the single row


async def test_seed_updates_changed_fields(db_session: AsyncSession) -> None:
    """A renamed company gets its name updated on re-seed."""
    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean())
    # Simulate a rename in the source.
    original = COMPANY_TICKERS["0"]["title"]

    class RenamedEdgar(StubEdgar):
        async def get_universe(self) -> list[dict[str, Any]]:
            rows = await super().get_universe()
            rows[0] = rows[0] | {"name": "NVIDIA Corporation"}
            return rows

    await seed_universe(db_session, edgar=RenamedEdgar(), european=StubEuropean())
    nvda = await db_session.get(Company, "NVDA")
    assert nvda is not None
    assert nvda.name == "NVIDIA Corporation"
    assert original  # fixture sanity


@pytest.mark.parametrize(
    ("ticker", "field", "expected"),
    [
        ("ASML", "currency", "EUR"),
        ("NVDA", "currency", "USD"),
    ],
)
async def test_currencies_by_region(
    db_session: AsyncSession, ticker: str, field: str, expected: str
) -> None:
    """Reporting currency is set per region (design §5.1.5)."""
    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean())
    row = await db_session.get(Company, ticker)
    assert row is not None
    assert getattr(row, field) == expected
