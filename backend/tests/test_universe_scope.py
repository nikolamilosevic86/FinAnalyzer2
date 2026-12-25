"""Universe scope: the common core universe versus the full screened set."""

from __future__ import annotations

import pytest
from app.db.models import Company
from app.universe import CORE_MAX_SIZE, scope_tickers
from sqlalchemy.ext.asyncio import AsyncSession


async def _companies(session: AsyncSession) -> None:
    session.add_all(
        [
            Company(ticker="SPX", name="S&P", currency="USD", is_sp500=True),
            Company(ticker="NDX", name="Nasdaq", currency="USD", is_nasdaq100=True),
            Company(ticker="EUR", name="Euro", currency="EUR", is_eurostoxx50=True),
            Company(ticker="DAX", name="Dax", currency="EUR", is_dax=True),
            Company(ticker="MICRO", name="Micro cap", currency="USD"),
            Company(ticker="GONE", name="Delisted", currency="USD", is_sp500=True, active=False),
        ]
    )
    await session.commit()


async def test_core_scope_is_the_union_of_the_four_index_lists(db_session: AsyncSession) -> None:
    await _companies(db_session)

    assert await scope_tickers(db_session, "core") == ["DAX", "EUR", "NDX", "SPX"]


async def test_full_scope_is_every_active_company(db_session: AsyncSession) -> None:
    await _companies(db_session)

    assert await scope_tickers(db_session, "full") == ["DAX", "EUR", "MICRO", "NDX", "SPX"]


def test_core_universe_stays_below_one_thousand_names() -> None:
    assert CORE_MAX_SIZE < 1000


async def test_unknown_scope_is_rejected(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="universe"):
        await scope_tickers(db_session, "everything")  # type: ignore[arg-type]


async def test_scope_defaults_to_core_and_round_trips(db_session: AsyncSession) -> None:
    from app.universe import load_scope, save_scope

    assert await load_scope(db_session) == "core"

    await save_scope(db_session, "full")
    assert await load_scope(db_session) == "full"

    await save_scope(db_session, "core")
    assert await load_scope(db_session) == "core"


async def test_a_corrupt_stored_scope_falls_back_to_core(db_session: AsyncSession) -> None:
    from app.db.models import AppSetting
    from app.universe import load_scope

    db_session.add(AppSetting(key="universe", value={"scope": "bogus"}))
    await db_session.commit()

    assert await load_scope(db_session) == "core"
