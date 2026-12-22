"""Universe seed job (P0.10): EDGAR + European index lists → company rows.

Upserts the tracked universe from two sources:

- **US**: SEC EDGAR ``company_tickers.json`` (via
  :class:`~app.ingestion.edgar.EdgarProvider`) — S&P 500-scale screen,
  USD reporting currency, CIK retained for EDGAR joins.
- **European**: Euro Stoxx 50 + DAX constituent lists (design §5.1.5) —
  EUR reporting currency, index-membership flags set.

Semantics:

- **Upsert**: existing rows get name/cik/currency/index flags refreshed;
  fields not owned by the seed (e.g. ``sector`` from yfinance profiles)
  are left untouched.
- **Idempotent**: re-running produces no duplicates and no state resets.
- **Delisted tickers are flagged, never deleted** (``active = false``) —
  price/news history must survive (implementation plan P0.10).
"""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company
from app.ingestion.edgar import EdgarProvider


# Protocol for the European constituent source (Wikipedia lists in
# production; stubbed in tests). Keeps the seed job decoupled from HTTP.
class EuropeanSource(Protocol):
    """Source of Euro Stoxx 50 / DAX constituent rows."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Return rows with ticker, name, index, currency."""
        ...


class WikipediaEuropeanSource:
    """Euro Stoxx 50 + DAX constituent lists from Wikipedia index pages.

    The live fetch lands with the P1.5 scheduler wiring; until then the
    seed job is exercised with injected sources in tests and the CLI.
    """

    name = "wikipedia"

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Fetch and parse both index constituent tables."""
        raise NotImplementedError("Wikipedia constituent fetch lands with P1.5 scheduler wiring")


async def seed_universe(
    session: AsyncSession,
    *,
    edgar: EdgarProvider | None = None,
    european: EuropeanSource | None = None,
) -> int:
    """Upsert the full universe and deactivate missing tickers.

    Args:
        session: Active async database session.
        edgar: EDGAR provider (defaults to a real :class:`EdgarProvider`).
        european: European constituent source (defaults to Wikipedia).

    Returns:
        The number of active company rows after the seed.
    """
    edgar = edgar or EdgarProvider()
    european = european or WikipediaEuropeanSource()

    us_rows = await edgar.get_universe()
    eu_rows = await european.get_constituents()

    existing = {row.ticker: row for row in (await session.execute(select(Company))).scalars().all()}

    seen: set[str] = set()
    for row in us_rows:
        ticker = row["ticker"].upper()
        seen.add(ticker)
        _upsert(
            session,
            existing,
            ticker=ticker,
            fields={
                "name": row["name"],
                "cik": row.get("cik"),
                "exchange": row.get("exchange"),
                "sector": row.get("sector"),
                "currency": row.get("currency", "USD"),
                "is_sp500": True,
                "active": True,
            },
        )

    for row in eu_rows:
        ticker = row["ticker"].upper()
        seen.add(ticker)
        fields = {
            "name": row["name"],
            "currency": row.get("currency", "EUR"),
            "active": True,
            "is_sp500": False,
            "is_eurostoxx50": row.get("index") == "eurostoxx50",
            "is_dax": row.get("index") == "dax",
        }
        # A US-listed European name (e.g. ADR) keeps its EDGAR identity.
        if ticker in existing and existing[ticker].cik:
            fields["cik"] = existing[ticker].cik
        _upsert(session, existing, ticker=ticker, fields=fields)

    # Delisted tickers: flag inactive, never delete (history must survive).
    delisted = [t for t in existing if t not in seen]
    if delisted:
        await session.execute(
            update(Company).where(Company.ticker.in_(delisted)).values(active=False)
        )

    await session.commit()
    return len(
        (await session.execute(select(Company).where(Company.active.is_(True)))).scalars().all()
    )


def _upsert(
    session: AsyncSession,
    existing: dict[str, Company],
    *,
    ticker: str,
    fields: dict[str, Any],
) -> None:
    """Insert or update one company row with the given fields.

    ``None`` values never overwrite an existing non-null value: the seed
    owns identity fields (name, cik, currency, index flags) but enrichment
    fields (sector, exchange, industry) come from other sources (yfinance
    profiles) and must survive re-seeding.
    """
    row = existing.get(ticker)
    if row is None:
        session.add(Company(ticker=ticker, **fields))
        return
    for key, value in fields.items():
        if value is None and getattr(row, key) is not None:
            continue
        setattr(row, key, value)
