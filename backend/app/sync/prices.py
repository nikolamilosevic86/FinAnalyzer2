"""Price sync job (P1.1): provider → price_daily upsert + derived indicators.

Per-ticker error isolation: one broken ticker never blocks the rest
(design §5.3 job 2). Upserts are idempotent — re-running the sync is a
no-op for already-stored (ticker, date) bars.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company, PriceDaily
from app.indicators import PricePoint, annualized_volatility, momentum, sma
from app.ingestion.base import NoDataError, ProviderError

logger = get_logger(__name__)

# Indicators (52-week range, SMA200, 12m momentum, 1y vol) look back one year; a
# long backfill must not stretch them.
INDICATOR_WINDOW_DAYS = 366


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
    *,
    period: str = "1y",
) -> SyncResult:
    """Sync daily prices for ``tickers`` and compute derived indicators.

    Args:
        session: Active async database session.
        provider: Price provider (usually a ProviderChain).
        tickers: Tickers to sync; unknown tickers are reported as failed.
        period: History window to request (``1y`` daily sync, ``10y`` backfill).
            Indicators always use only the trailing :data:`INDICATOR_WINDOW_DAYS`.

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
            rows = (
                await provider.get_prices(ticker)
                if period == "1y"
                else await provider.get_prices(ticker, period)  # type: ignore[call-arg]
            )
        except NoDataError as exc:
            result.failed[ticker] = f"no data: {exc}"
            continue
        except ProviderError as exc:
            result.failed[ticker] = f"provider error: {exc}"
            continue
        written = await _upsert_rows(session, ticker, rows)
        if written == 0:
            # Every bar was NaN/malformed — nothing usable came back.
            result.failed[ticker] = "no usable price rows (all NaN or malformed)"
            continue
        result.rows_upserted += written
        result.indicators[ticker] = _compute_indicators(rows)
        result.succeeded.append(ticker)
    await session.commit()
    return result


async def _upsert_rows(session: AsyncSession, ticker: str, rows: list[dict[str, Any]]) -> int:
    """Upsert one ticker's bars; returns the number of rows written.

    Uses a dialect-aware insert: PostgreSQL ``ON CONFLICT DO UPDATE`` in
    production (backed by the ``uq_price_daily_ticker_date`` unique
    constraint), per-row existence checks on other dialects (SQLite
    tests). Malformed rows are skipped, not fatal — one bad bar must not
    lose the ticker's whole history.
    """
    if not rows:
        return 0
    # One bar per date (the last one wins): Yahoo can repeat the latest bar, and a
    # duplicate would break the multi-row upsert for the whole batch.
    by_date: dict[date, dict[str, Any]] = {}
    for row in rows:
        try:
            close = _finite(row["close"])
            if close is None:
                # NaN/None close — incomplete bar (e.g. Yahoo's current
                # trading day on non-US listings); never store it.
                logger.warning(
                    "price_row_skipped", ticker=ticker, reason="nan close", row=str(row)[:120]
                )
                continue
            day = date.fromisoformat(str(row["date"]))
            # open/high/low are NOT NULL: a bar that only has a close uses it for all.
            by_date[day] = {
                "ticker": ticker,
                "date": day,
                "open": _finite(row.get("open")) or close,
                "high": _finite(row.get("high")) or close,
                "low": _finite(row.get("low")) or close,
                "close": close,
                "adj_close": _finite(row.get("adj_close")) or close,
                "volume": int(row.get("volume") or 0),
            }
        except (KeyError, ValueError, ArithmeticError) as exc:
            logger.warning("price_row_skipped", ticker=ticker, row=str(row)[:120], error=str(exc))
            continue
    values = list(by_date.values())
    if not values:
        return 0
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
            existing_row: PriceDaily | None = (
                await session.get(PriceDaily, row_id) if row_id is not None else None
            )
            if existing_row is not None:
                for key in ("open", "high", "low", "close", "adj_close", "volume"):
                    setattr(existing_row, key, value[key])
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


def _finite(value: Any) -> Decimal | None:
    """Convert a cell to Decimal, mapping NaN/None to ``None``.

    Defense in depth: the yfinance provider already drops NaN bars, but a
    NaN that slips through from any provider must not poison ``max()`` /
    ``min()`` / the indicators (a NaN comparison raises InvalidOperation).
    """
    try:
        number = Decimal(str(value))
    except Exception:  # noqa: BLE001 — any unparseable cell is not a price
        return None
    if number.is_nan():
        return None
    return number


def _compute_indicators(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute derived indicators from a ticker's synced bars.

    Returns a dict with SMA50/SMA200 (price units or None), 52w high/low
    (intraday extremes over the window, price units), 6m/12m momentum and
    1y annualized volatility (decimal fractions or None when the window is
    not covered). NaN/None cells are excluded from every computation.
    """
    series: list[PricePoint] = []
    highs: list[Decimal] = []
    lows: list[Decimal] = []
    dated = [str(row["date"]) for row in rows if row.get("date")]
    if dated:
        cutoff = date.fromisoformat(max(dated)) - timedelta(days=INDICATOR_WINDOW_DAYS)
        rows = [
            row
            for row in rows
            if row.get("date") and date.fromisoformat(str(row["date"])) >= cutoff
        ]
    for row in rows:
        close = _finite(row.get("close"))
        if close is None:
            continue
        series.append((date.fromisoformat(str(row["date"])), close))
        high = _finite(row.get("high"))
        low = _finite(row.get("low"))
        if high is not None:
            highs.append(high)
        if low is not None:
            lows.append(low)
    series.sort(key=lambda point: point[0])
    closes = [close for _, close in series]
    return {
        "sma50": sma(closes, 50),
        "sma200": sma(closes, 200),
        "high_52w": max(highs) if highs else None,
        "low_52w": min(lows) if lows else None,
        "momentum_6m": momentum(series, months=6),
        "momentum_12m": momentum(series, months=12),
        "vol_1y": annualized_volatility(series),
    }
