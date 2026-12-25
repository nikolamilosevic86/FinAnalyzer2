"""Universe seed job tests (P0.10).

The seed job upserts company rows from EDGAR (US) + European index
constituent lists, sets currency/index flags, and marks delisted tickers
inactive (never deletes — price/news history must survive).
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.db.models import Company
from app.ingestion.base import ProviderError
from app.ingestion.edgar import EdgarProvider
from app.seeds.universe import seed_universe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from ingestion.fixtures.edgar.company_tickers import (
    COMPANY_TICKERS,
    COMPANY_TICKERS_EXCHANGE,
)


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
                "exchange": "Nasdaq",
                "sector": None,
                "currency": "USD",
            }
            for record in COMPANY_TICKERS.values()
        ]


@pytest.fixture(autouse=True)
def _no_live_nasdaq100(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests that do not inject a Nasdaq-100 source must never hit Wikipedia."""
    monkeypatch.setattr("app.seeds.universe.WikipediaNasdaq100Source", lambda: FailingNasdaq100())


class StubNasdaq100:
    """Nasdaq-100 constituent source returning a fixed member list."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        return [{"ticker": "NVDA"}, {"ticker": "AAPL"}]


class FailingNasdaq100:
    """Nasdaq-100 source whose upstream pages are unusable."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        raise ProviderError("wikipedia: no usable Nasdaq-100 list")


class StubSP500:
    """S&P 500 constituent source returning a fixed member list."""

    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self._rows = (
            rows
            if rows is not None
            else [
                {"ticker": "NVDA", "sector": "Information Technology"},
                {"ticker": "MSFT", "sector": "Information Technology"},
                {"ticker": "AAPL", "sector": "Information Technology"},
            ]
        )

    async def get_constituents(self) -> list[dict[str, Any]]:
        return self._rows


class FailingSP500:
    """S&P 500 source whose upstream page is unreachable."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        raise ProviderError("wikipedia: HTTP 503 for List_of_S%26P_500_companies")


class ExtraUSEdgar(StubEdgar):
    """EDGAR stub adding a listed US name that is not an S&P 500 member."""

    async def get_universe(self) -> list[dict[str, Any]]:
        rows = await super().get_universe()
        return [
            *rows,
            {
                "ticker": "EXAM",
                "cik": "0001001288",
                "name": "Example American Corp",
                "exchange": "NYSE American",
                "sector": None,
                "currency": "USD",
            },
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
    count = await seed_universe(
        db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500()
    )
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
    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500())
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
    first_count = await seed_universe(
        db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500()
    )
    # Mutate a row to prove the re-run does not clobber manual state.
    nvda = await db_session.get(Company, "NVDA")
    assert nvda is not None
    nvda.sector = "Technology"
    nvda.industry = "Semiconductors"

    second_count = await seed_universe(
        db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500()
    )
    rows = (await db_session.execute(select(Company))).scalars().all()

    assert second_count == first_count == 5
    assert len(rows) == 5
    nvda_after = await db_session.get(Company, "NVDA")
    assert nvda_after is not None
    assert nvda_after.industry == "Semiconductors"  # untouched on re-seed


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

    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500())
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

    await seed_universe(
        db_session, edgar=StubEdgar(), european=DualIndexSource(), sp500=StubSP500()
    )
    sap = await db_session.get(Company, "SAP.DE")

    assert sap is not None
    assert sap.is_eurostoxx50 is True
    assert sap.is_dax is True  # both flags on the single row


async def test_seed_updates_changed_fields(db_session: AsyncSession) -> None:
    """A renamed company gets its name updated on re-seed."""
    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500())
    # Simulate a rename in the source.
    original = COMPANY_TICKERS["0"]["title"]

    class RenamedEdgar(StubEdgar):
        async def get_universe(self) -> list[dict[str, Any]]:
            rows = await super().get_universe()
            rows[0] = rows[0] | {"name": "NVIDIA Corporation"}
            return rows

    await seed_universe(
        db_session, edgar=RenamedEdgar(), european=StubEuropean(), sp500=StubSP500()
    )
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
    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500())
    row = await db_session.get(Company, ticker)
    assert row is not None
    assert getattr(row, field) == expected


async def test_sp500_members_flagged_from_constituent_source(
    db_session: AsyncSession,
) -> None:
    """US names in the S&P 500 constituent list get ``is_sp500``."""
    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=StubSP500())

    for ticker in ("NVDA", "MSFT", "AAPL"):
        row = await db_session.get(Company, ticker)
        assert row is not None
        assert row.is_sp500 is True


async def test_us_non_member_not_flagged_sp500(db_session: AsyncSession) -> None:
    """A listed US name outside the S&P 500 is in the universe, not flagged.

    Regression: every EDGAR ticker used to be flagged ``is_sp500 = True``.
    """
    await seed_universe(
        db_session, edgar=ExtraUSEdgar(), european=StubEuropean(), sp500=StubSP500()
    )
    exam = await db_session.get(Company, "EXAM")

    assert exam is not None
    assert exam.active is True
    assert exam.is_sp500 is False


async def test_sp500_gics_sector_applied_to_members(db_session: AsyncSession) -> None:
    """Members get their GICS sector; non-members keep sector unset."""
    await seed_universe(
        db_session, edgar=ExtraUSEdgar(), european=StubEuropean(), sp500=StubSP500()
    )
    nvda = await db_session.get(Company, "NVDA")
    exam = await db_session.get(Company, "EXAM")

    assert nvda is not None and exam is not None
    assert nvda.sector == "Information Technology"
    assert exam.sector is None


async def test_sp500_share_class_tickers_match_edgar(db_session: AsyncSession) -> None:
    """Wikipedia "BRK.B" matches EDGAR "BRK-B" (dot → dash normalization)."""

    class BerkshireEdgar(StubEdgar):
        async def get_universe(self) -> list[dict[str, Any]]:
            return [
                {
                    "ticker": "BRK-B",
                    "cik": "0001067983",
                    "name": "BERKSHIRE HATHAWAY INC",
                    "exchange": "NYSE",
                    "sector": None,
                    "currency": "USD",
                }
            ]

    sp500 = StubSP500([{"ticker": "BRK.B", "sector": "Financials"}])
    await seed_universe(db_session, edgar=BerkshireEdgar(), european=StubEuropean(), sp500=sp500)
    brk = await db_session.get(Company, "BRK-B")

    assert brk is not None
    assert brk.is_sp500 is True
    assert brk.sector == "Financials"


async def test_sp500_source_failure_keeps_existing_flags(
    db_session: AsyncSession,
) -> None:
    """If the S&P 500 list is unavailable, existing flags are untouched.

    Fail closed: neither marking everyone a member nor wiping membership.
    """
    db_session.add_all(
        [
            Company(ticker="NVDA", name="NVIDIA", currency="USD", is_sp500=True),
            Company(ticker="MSFT", name="Microsoft", currency="USD", is_sp500=False),
        ]
    )
    await db_session.commit()

    with capture_logs() as logs:
        await seed_universe(
            db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=FailingSP500()
        )
    nvda = await db_session.get(Company, "NVDA")
    msft = await db_session.get(Company, "MSFT")
    aapl = await db_session.get(Company, "AAPL")

    assert nvda is not None and msft is not None and aapl is not None
    assert nvda.is_sp500 is True
    assert msft.is_sp500 is False
    assert aapl.is_sp500 is False  # new row: not claimed as a member
    assert any(entry["log_level"] == "warning" for entry in logs)


async def test_otc_and_unlisted_tickers_excluded_from_seed(
    db_session: AsyncSession,
) -> None:
    """The real EDGAR exchange screen keeps OTC/no-exchange names out."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=COMPANY_TICKERS_EXCHANGE)

    edgar = EdgarProvider(
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="https://www.sec.gov"
        )
    )
    await seed_universe(db_session, edgar=edgar, european=StubEuropean(), sp500=StubSP500())
    tickers = set((await db_session.execute(select(Company.ticker))).scalars().all())

    assert {"NVDA", "BRK-B", "EXAM"} <= tickers
    assert "EXOTC" not in tickers
    assert "EXNUL" not in tickers


async def test_nasdaq100_members_flagged_and_others_cleared(db_session: AsyncSession) -> None:
    """Members get ``is_nasdaq100``; a name that left the index is cleared."""
    db_session.add(Company(ticker="MSFT", name="Microsoft", currency="USD", is_nasdaq100=True))
    await db_session.commit()

    await seed_universe(
        db_session,
        edgar=StubEdgar(),
        european=StubEuropean(),
        sp500=StubSP500(),
        nasdaq100=StubNasdaq100(),
    )

    flags = {
        row.ticker: row.is_nasdaq100
        for row in (await db_session.execute(select(Company))).scalars()
    }
    assert flags["NVDA"] is True and flags["AAPL"] is True
    assert flags["MSFT"] is False


async def test_nasdaq100_source_failure_keeps_existing_flags(db_session: AsyncSession) -> None:
    """An unavailable list must neither wipe nor invent Nasdaq-100 membership."""
    db_session.add(Company(ticker="MSFT", name="Microsoft", currency="USD", is_nasdaq100=True))
    await db_session.commit()

    await seed_universe(
        db_session,
        edgar=StubEdgar(),
        european=StubEuropean(),
        sp500=StubSP500(),
        nasdaq100=FailingNasdaq100(),
    )
    msft = await db_session.get(Company, "MSFT")
    nvda = await db_session.get(Company, "NVDA")

    assert msft is not None and nvda is not None
    assert msft.is_nasdaq100 is True
    assert nvda.is_nasdaq100 is False


async def test_sp500_entry_date_is_stored_and_cleared_for_leavers(db_session: AsyncSession) -> None:
    """``sp500_added`` is the index-entry date; a company that left the index loses it."""
    from datetime import date

    db_session.add(
        Company(ticker="MSFT", name="Microsoft", currency="USD", sp500_added=date(1994, 6, 1))
    )
    await db_session.commit()
    sp500 = StubSP500(
        [{"ticker": "NVDA", "sector": "Information Technology", "added": "2001-11-30"}]
    )

    await seed_universe(db_session, edgar=StubEdgar(), european=StubEuropean(), sp500=sp500)
    nvda = await db_session.get(Company, "NVDA")
    msft = await db_session.get(Company, "MSFT")

    assert nvda is not None and msft is not None
    assert nvda.sp500_added == date(2001, 11, 30)
    assert msft.sp500_added is None


class _ListedEuropean:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def get_constituents(self) -> list[dict[str, Any]]:
        return self._rows


async def test_a_company_that_leaves_the_dax_loses_the_flag(db_session: AsyncSession) -> None:
    """Flags come from the current lists only: both lists merge, stale flags clear."""
    sp500 = StubSP500([])
    both = _ListedEuropean(
        [
            {"ticker": "ZAL.DE", "name": "Zalando", "index": "dax", "currency": "EUR"},
            {"ticker": "SAP.DE", "name": "SAP", "index": "dax", "currency": "EUR"},
            {"ticker": "SAP.DE", "name": "SAP", "index": "eurostoxx50", "currency": "EUR"},
        ]
    )
    await seed_universe(db_session, edgar=StubEdgar(), european=both, sp500=sp500)
    later = _ListedEuropean(
        [
            {"ticker": "ZAL.DE", "name": "Zalando", "index": "eurostoxx50", "currency": "EUR"},
            {"ticker": "SAP.DE", "name": "SAP", "index": "dax", "currency": "EUR"},
            {"ticker": "SAP.DE", "name": "SAP", "index": "eurostoxx50", "currency": "EUR"},
        ]
    )

    await seed_universe(db_session, edgar=StubEdgar(), european=later, sp500=sp500)
    zal = await db_session.get(Company, "ZAL.DE")
    sap = await db_session.get(Company, "SAP.DE")

    assert zal is not None and sap is not None
    assert (zal.is_dax, zal.is_eurostoxx50) == (False, True)
    assert (sap.is_dax, sap.is_eurostoxx50) == (True, True)
