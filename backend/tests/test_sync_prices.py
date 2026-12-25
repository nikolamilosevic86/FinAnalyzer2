"""Price sync job tests (P1.1).

The sync upserts provider prices into ``price_daily``, computes derived
indicators, isolates per-ticker failures, and is idempotent on re-run.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from app.db.models import Company, PriceDaily
from app.sync.prices import PriceSyncError, sync_prices
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class FlakyProvider:
    """Provider returning prices for some tickers, failing for others."""

    name = "flaky"

    def __init__(self, ok: list[str], broken: list[str]) -> None:
        self._ok = set(ok)
        self._broken = set(broken)

    async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
        if ticker in self._broken:
            raise PriceSyncError(f"{self.name}: upstream failure for {ticker}")
        if ticker not in self._ok:
            from app.ingestion.base import NoDataError

            raise NoDataError(f"{self.name}: no data for {ticker}")
        return [
            {
                "ticker": ticker,
                "date": "2026-12-17",
                "open": Decimal("100"),
                "high": Decimal("102"),
                "low": Decimal("99"),
                "close": Decimal("101"),
                "adj_close": Decimal("100.8"),
                "volume": 1_000_000,
            },
            {
                "ticker": ticker,
                "date": "2026-12-18",
                "open": Decimal("101"),
                "high": Decimal("103"),
                "low": Decimal("100"),
                "close": Decimal("102.5"),
                "adj_close": Decimal("102.3"),
                "volume": 1_200_000,
            },
        ]


async def _seed_companies(session: AsyncSession, tickers: list[str]) -> None:
    for ticker in tickers:
        session.add(Company(ticker=ticker, name=ticker, currency="USD"))
    await session.commit()


async def test_price_sync_upserts_rows(db_session: AsyncSession) -> None:
    """Provider rows land in price_daily for the requested tickers."""
    await _seed_companies(db_session, ["AAPL"])
    result = await sync_prices(db_session, FlakyProvider(ok=["AAPL"], broken=[]), ["AAPL"])

    assert result.succeeded == ["AAPL"]
    assert result.failed == {}
    count = await db_session.scalar(
        select(func.count()).select_from(PriceDaily).where(PriceDaily.ticker == "AAPL")
    )
    assert count == 2


async def test_price_sync_is_idempotent(db_session: AsyncSession) -> None:
    """Re-running the sync does not duplicate rows."""
    await _seed_companies(db_session, ["AAPL"])
    provider = FlakyProvider(ok=["AAPL"], broken=[])
    await sync_prices(db_session, provider, ["AAPL"])
    await sync_prices(db_session, provider, ["AAPL"])

    count = await db_session.scalar(
        select(func.count()).select_from(PriceDaily).where(PriceDaily.ticker == "AAPL")
    )
    assert count == 2


async def test_partial_failure_does_not_block_other_tickers(
    db_session: AsyncSession,
) -> None:
    """One broken ticker does not prevent the others from syncing."""
    tickers = ["AAPL", "BAD", "MSFT"]
    await _seed_companies(db_session, tickers)
    result = await sync_prices(
        db_session, FlakyProvider(ok=["AAPL", "MSFT"], broken=["BAD"]), tickers
    )

    assert result.succeeded == ["AAPL", "MSFT"]
    assert set(result.failed) == {"BAD"}
    for ticker in ("AAPL", "MSFT"):
        count = await db_session.scalar(
            select(func.count()).select_from(PriceDaily).where(PriceDaily.ticker == ticker)
        )
        assert count == 2
    bad_count = await db_session.scalar(
        select(func.count()).select_from(PriceDaily).where(PriceDaily.ticker == "BAD")
    )
    assert bad_count == 0


async def test_sync_skips_unknown_tickers(db_session: AsyncSession) -> None:
    """Tickers without a company row are skipped (FK integrity)."""
    result = await sync_prices(db_session, FlakyProvider(ok=["ORPHAN"], broken=[]), ["ORPHAN"])
    assert result.succeeded == []
    assert "ORPHAN" in result.failed


async def test_sync_returns_derived_indicators(db_session: AsyncSession) -> None:
    """The sync result carries derived indicators per ticker."""
    await _seed_companies(db_session, ["AAPL"])
    result = await sync_prices(db_session, FlakyProvider(ok=["AAPL"], broken=[]), ["AAPL"])

    indicators = result.indicators["AAPL"]
    assert indicators["sma50"] is None  # 2 bars < 50
    assert indicators["high_52w"] == Decimal("103")
    assert indicators["low_52w"] == Decimal("99")
    assert indicators["momentum_6m"] is None
    assert indicators["momentum_12m"] is None
    assert indicators["vol_1y"] is None


def test_price_sync_error_is_typed() -> None:
    """PriceSyncError is a distinct, typed failure."""
    with pytest.raises(PriceSyncError):
        raise PriceSyncError("boom")


class NanProvider:
    """Provider emitting a NaN bar (Yahoo's incomplete trading day)."""

    name = "nan-provider"

    async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
        return [
            {
                "ticker": ticker,
                "date": "2026-12-17",
                "open": Decimal("100"),
                "high": Decimal("102"),
                "low": Decimal("99"),
                "close": Decimal("101"),
                "adj_close": Decimal("100.8"),
                "volume": 1_000_000,
            },
            {
                "ticker": ticker,
                "date": "2026-12-18",
                "open": Decimal("nan"),
                "high": Decimal("nan"),
                "low": Decimal("nan"),
                "close": Decimal("nan"),
                "adj_close": Decimal("nan"),
                "volume": 695_149,
            },
        ]


async def test_nan_bars_skipped_not_stored(db_session: AsyncSession) -> None:
    """NaN bars (incomplete trading day) are dropped, never stored."""
    await _seed_companies(db_session, ["AAPL"])
    result = await sync_prices(db_session, NanProvider(), ["AAPL"])

    assert result.succeeded == ["AAPL"]
    assert result.rows_upserted == 1  # only the valid bar
    count = await db_session.scalar(
        select(func.count()).select_from(PriceDaily).where(PriceDaily.ticker == "AAPL")
    )
    assert count == 1
    # Indicators computed from the surviving bar only — no InvalidOperation.
    assert result.indicators["AAPL"]["high_52w"] == Decimal("102")


async def test_all_nan_bars_reported_as_no_data(db_session: AsyncSession) -> None:
    """A ticker whose every bar is NaN is reported failed, not stored."""

    class AllNanProvider(NanProvider):
        async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
            rows = await super().get_prices(ticker)
            return [row | {"close": Decimal("nan")} for row in rows[:1]]

    await _seed_companies(db_session, ["AAPL"])
    result = await sync_prices(db_session, AllNanProvider(), ["AAPL"])
    assert result.succeeded == []
    assert "AAPL" in result.failed


async def test_volume_above_int32_range_is_stored(db_session: AsyncSession) -> None:
    """Mega-cap/ETF volume above the int32 max must persist, not crash.

    Regression: RWAX traded 2,307,462,300 shares in a day; the ``volume``
    column was ``Integer`` (int32, max 2,147,483,647), so asyncpg rejected
    the upsert with ``value out of int32 range`` and the whole backfill
    aborted. Volume is a share count and must be 64-bit.
    """

    class HugeVolumeProvider:
        name = "huge-volume"

        async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
            return [
                {
                    "ticker": ticker,
                    "date": "2026-12-23",
                    "open": Decimal("0.0001"),
                    "high": Decimal("0.0002"),
                    "low": Decimal("0.0001"),
                    "close": Decimal("0.0002"),
                    "adj_close": Decimal("0.0002"),
                    "volume": 2_307_462_300,  # > 2**31 - 1
                },
            ]

    await _seed_companies(db_session, ["RWAX"])
    result = await sync_prices(db_session, HugeVolumeProvider(), ["RWAX"])

    assert result.succeeded == ["RWAX"]
    assert result.failed == {}
    stored = await db_session.scalar(select(PriceDaily.volume).where(PriceDaily.ticker == "RWAX"))
    assert stored == 2_307_462_300


async def test_indicators_use_only_the_trailing_year_of_a_long_history(
    db_session: AsyncSession,
) -> None:
    """52-week high/low must not see the 10-year backfill."""
    from datetime import date, timedelta

    class LongHistory:
        name = "long"

        async def get_prices(self, ticker: str, period: str = "1y") -> list[dict[str, Any]]:
            last = date(2026, 12, 18)
            rows = []
            for offset in range(2500):
                price = Decimal("500") if offset > 2000 else Decimal("10")
                rows.append(
                    {
                        "ticker": ticker,
                        "date": (last - timedelta(days=2500 - offset)).isoformat(),
                        "open": price,
                        "high": price + 1,
                        "low": price - 1,
                        "close": price,
                        "adj_close": price,
                        "volume": 1,
                    }
                )
            return rows

    await _seed_companies(db_session, ["AAPL"])
    result = await sync_prices(db_session, LongHistory(), ["AAPL"])

    indicators = result.indicators["AAPL"]
    assert indicators["low_52w"] == Decimal("499")
    assert indicators["high_52w"] == Decimal("501")


class _RowsProvider:
    name = "rows"

    def __init__(self, rows: dict[str, list[dict[str, Any]]]) -> None:
        self._rows = rows

    async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
        return self._rows[ticker]


def _bar(day: str, close: str, **over: Any) -> dict[str, Any]:
    bar: dict[str, Any] = {
        "ticker": "X",
        "date": day,
        "open": Decimal(close),
        "high": Decimal(close),
        "low": Decimal(close),
        "close": Decimal(close),
        "adj_close": Decimal(close),
        "volume": 1,
    }
    bar.update(over)
    return bar


async def test_duplicate_dates_and_missing_ohl_do_not_lose_the_batch(
    db_session: AsyncSession,
) -> None:
    """Yahoo can repeat the last bar and send null open/high/low; neither is fatal."""
    for ticker in ("AAPL", "MSFT"):
        db_session.add(Company(ticker=ticker, name=ticker, currency="USD"))
    await db_session.commit()
    provider = _RowsProvider(
        {
            "AAPL": [_bar("2026-12-17", "100")],
            "MSFT": [
                _bar("2026-12-17", "50", open=None, high=None, low=None),
                _bar("2026-12-18", "51"),
                _bar("2026-12-18", "52"),
            ],
        }
    )

    result = await sync_prices(db_session, provider, ["AAPL", "MSFT"])

    assert sorted(result.succeeded) == ["AAPL", "MSFT"]
    rows = (
        await db_session.execute(
            select(PriceDaily.date, PriceDaily.close, PriceDaily.open)
            .where(PriceDaily.ticker == "MSFT")
            .order_by(PriceDaily.date)
        )
    ).all()
    assert [(str(d), float(c)) for d, c, _ in rows] == [("2026-12-17", 50.0), ("2026-12-18", 52.0)]
    assert float(rows[0][2]) == 50.0  # missing open falls back to the close
