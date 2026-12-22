"""Price sync job (P1.1): provider → price_daily upsert + derived indicators.

Per-ticker error isolation: one broken ticker never blocks the rest
(design §5.3 job 2). Upserts are idempotent — re-running the sync is a
no-op for already-stored (ticker, date) bars.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company, PriceDaily
from app.indicators import PricePoint, annualized_volatility, momentum, sma
from app.ingestion.base import NoDataError, ProviderError


# A provider able to serve daily prices (structural subset of DataProvider).
class PriceProvider(Protocol):
    """Provider exposing ``get_prices``."""

    name: str

    async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
        """Return daily OHLCV bars for ``ticker``."""
        ...


@dataclass
class SyncResult:
    """Outcome of one price-sync run."""

    succeeded: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    indicators: dict[str, dict[str, Any]] = field(default_factory=dict)
    rows_upserted: int = 0


class PriceSyncError(ProviderError):
    """Raised by providers/sync plumbing on price-sync failures."""


async def sync_prices(
    session: AsyncSession,
    provider: PriceProvider,
    tickers: list[str],
) -> SyncResult:
    """Sync daily prices for ``tickers`` and compute derived indicators.

    Args:
        session: Active async database session.
        provider: Price provider (usually a ProviderChain).
        tickers: Tickers to sync; unknown tickers are reported as failed.

    Returns:
        A :class:`SyncResult` with per-ticker outcomes and indicators.
    """
    known = set((await session.execute(select(Company.ticker))).scalars().all())
    result = SyncResult()
    for ticker in tickers:
        if ticker not in known:
            result.failed[ticker] = "unknown ticker (no company row)"
            continue
        try:
            rows = await provider.get_prices(ticker)
        except NoDataError as exc:
            result.failed[ticker] = f"no data: {exc}"
            continue
        except ProviderError as exc:
            result.failed[ticker] = f"provider error: {exc}"
            continue
        result.rows_upserted += await _upsert_rows(session, ticker, rows)
        result.indicators[ticker] = _compute_indicators(rows)
        result.succeeded.append(ticker)
    await session.commit()
    return result


async def _upsert_rows(session: AsyncSession, ticker: str, rows: list[dict[str, Any]]) -> int:
    """Upsert one ticker's bars; returns the number of rows written.

    Uses a dialect-aware insert: PostgreSQL ``ON CONFLICT DO UPDATE`` in
    production, per-row existence checks on other dialects (SQLite tests).
    """
    if not rows:
        return 0
    values = [
        {
            "ticker": ticker,
            "date": date.fromisoformat(str(row["date"])),
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["close"],
            "adj_close": row["adj_close"],
            "volume": row["volume"],
        }
        for row in rows
    ]
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = pg_insert(PriceDaily).values(values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["ticker", "date"],
            set_={
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "adj_close": stmt.excluded.adj_close,
                "volume": stmt.excluded.volume,
            },
        )
        await session.execute(stmt)
        return len(values)

    existing = set(
        (
            await session.execute(select(PriceDaily.date).where(PriceDaily.ticker == ticker))
        ).scalars()
    )
    written = 0
    for value in values:
        if value["date"] in existing:
            row_id = await _existing_id(session, ticker, value["date"])
            row = await session.get(PriceDaily, row_id) if row_id is not None else None
            if row is not None:
                for key in ("open", "high", "low", "close", "adj_close", "volume"):
                    setattr(row, key, value[key])
                written += 1
            continue
        session.add(PriceDaily(**value))
        written += 1
    return written


async def _existing_id(session: AsyncSession, ticker: str, day: date) -> int | None:
    """Look up the primary key of an existing (ticker, date) bar."""
    result = await session.execute(
        select(PriceDaily.id).where(PriceDaily.ticker == ticker, PriceDaily.date == day)
    )
    return result.scalar_one_or_none()


def _compute_indicators(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute derived indicators from a ticker's synced bars.

    Returns a dict with SMA50/SMA200 (price units or None), 52w high/low
    (intraday extremes over the window, price units), 6m/12m momentum and
    1y annualized volatility (decimal fractions or None when the window is
    not covered).
    """
    series: list[PricePoint] = [
        (date.fromisoformat(str(row["date"])), Decimal(str(row["close"]))) for row in rows
    ]
    series.sort(key=lambda point: point[0])
    closes = [close for _, close in series]
    highs = [Decimal(str(row["high"])) for row in rows]
    lows = [Decimal(str(row["low"])) for row in rows]
    return {
        "sma50": sma(closes, 50),
        "sma200": sma(closes, 200),
        "high_52w": max(highs) if highs else None,
        "low_52w": min(lows) if lows else None,
        "momentum_6m": momentum(series, months=6),
        "momentum_12m": momentum(series, months=12),
        "vol_1y": annualized_volatility(series),
    }
