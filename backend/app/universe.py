"""Analysis universe scopes: a common core set versus every screened company.

The seed job screens ~10,000 listed US names plus European large caps. Refreshing
and analysing all of them on every run is slow, so the default **core** universe is
the union of four index lists — S&P 500, Nasdaq-100, Euro Stoxx 50 and DAX — which
is a few hundred names (< 1,000). The **full** universe (every active company) stays
available as an explicit choice.
"""

from __future__ import annotations

from typing import Any, Literal, get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AppSetting, Company

UniverseScope = Literal["core", "full"]
UNIVERSE_SCOPES: tuple[str, ...] = get_args(UniverseScope)
DEFAULT_UNIVERSE_SCOPE: UniverseScope = "core"
# Sanity ceiling for the union of the four index lists (about 650 names in practice).
CORE_MAX_SIZE = 999
SETTINGS_KEY = "universe"


def is_core() -> Any:
    """SQL predicate: member of S&P 500, Nasdaq-100, Euro Stoxx 50 or DAX."""
    return (
        Company.is_sp500.is_(True)
        | Company.is_nasdaq100.is_(True)
        | Company.is_eurostoxx50.is_(True)
        | Company.is_dax.is_(True)
    )


def scope_filter(scope: UniverseScope) -> Any:
    """SQL predicate selecting the active companies of ``scope``.

    Args:
        scope: ``"core"`` (index members) or ``"full"`` (every active company).

    Returns:
        A SQLAlchemy boolean expression over :class:`Company`.

    Raises:
        ValueError: ``scope`` is not a known universe scope.
    """
    if scope == "core":
        return Company.active.is_(True) & is_core()
    if scope == "full":
        return Company.active.is_(True)
    raise ValueError(f"unknown universe scope: {scope!r}")


async def scope_tickers(session: AsyncSession, scope: UniverseScope) -> list[str]:
    """Sorted tickers of the active companies in ``scope``."""
    rows = await session.execute(select(Company.ticker).where(scope_filter(scope)))
    return sorted(rows.scalars())


async def load_scope(session: AsyncSession) -> UniverseScope:
    """The stored analysis scope (``core`` when unset or unreadable)."""
    row = await session.get(AppSetting, SETTINGS_KEY)
    value = row.value.get("scope") if row is not None and isinstance(row.value, dict) else None
    return "full" if value == "full" else DEFAULT_UNIVERSE_SCOPE


async def save_scope(session: AsyncSession, scope: UniverseScope) -> None:
    """Persist the analysis scope (committed).

    Raises:
        ValueError: ``scope`` is not a known universe scope.
    """
    if scope not in UNIVERSE_SCOPES:
        raise ValueError(f"unknown universe scope: {scope!r}")
    row = await session.get(AppSetting, SETTINGS_KEY)
    if row is None:
        session.add(AppSetting(key=SETTINGS_KEY, value={"scope": scope}))
    else:
        row.value = {"scope": scope}
    await session.commit()
