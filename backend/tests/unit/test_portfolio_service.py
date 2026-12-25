"""Unit tests for the portfolio service's data plumbing (review fixes).

``_price_matrix`` must return an **(assets, observations)** matrix — the
caller indexes rows by asset position and feeds ``matrix.T`` to the
Ledoit–Wolf estimator. A transposed matrix silently computes μ/covariance
from the wrong axis (days instead of tickers) whenever observations exceed
assets, and raises IndexError otherwise.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import numpy as np
import pytest
from app.db.models import Company, PriceDaily
from app.portfolio.service import _price_matrix

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def _seed_prices(session: AsyncSession, tickers: list[float]) -> None:
    """Seed one company per entry; adj_close follows the entry's level."""
    base = date.today()
    for i, level in enumerate(tickers):
        ticker = f"T{i}"
        session.add(Company(ticker=ticker, name=f"N{i}", currency="USD"))
        for offset in range(30):
            day = base - timedelta(days=offset)
            # Distinct per-ticker series: level grows with i, slope with i.
            close = Decimal(str(level + offset * i * 0.5))
            session.add(
                PriceDaily(
                    ticker=ticker,
                    date=day,
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=close,
                    volume=1_000_000,
                )
            )
    await session.commit()


async def test_price_matrix_rows_are_assets_not_days(db_session: AsyncSession) -> None:
    """Row means of the returned matrix are per-TICKER return means.

    Regression: the matrix was returned transposed (observations × assets),
    so the caller's per-asset row indexing actually selected days — the
    optimizer computed μ and covariance from the wrong axis entirely.
    """
    await _seed_prices(db_session, [100.0, 200.0, 300.0])
    matrix, kept = await _price_matrix(db_session, ["T0", "T1", "T2"])
    assert kept == ["T0", "T1", "T2"]
    assert matrix.shape == (3, 29)  # (assets, observations)

    # Hand-computed per-ticker mean daily returns.
    expected: list[float] = []
    for i, level in enumerate([100.0, 200.0, 300.0]):
        series = np.array([level + offset * i * 0.5 for offset in range(29, -1, -1)])
        rets = series[1:] / series[:-1] - 1.0
        expected.append(float(rets.mean()))
    row_means = matrix.mean(axis=1)
    np.testing.assert_allclose(row_means, expected, rtol=1e-10)


async def test_price_matrix_supports_more_assets_than_observations(
    db_session: AsyncSession,
) -> None:
    """Row indexing stays valid when assets exceed observations.

    Regression: with the transposed shape, selecting asset rows beyond the
    observation count raised IndexError (a 500 from the optimize endpoint).
    """
    # 30 tickers × 25 days → 24 observations < 30 assets.
    base = date.today()
    for i in range(30):
        ticker = f"T{i}"
        db_session.add(Company(ticker=ticker, name=f"N{i}", currency="USD"))
        for offset in range(25):
            day = base - timedelta(days=offset)
            close = Decimal(str(100 + i))
            db_session.add(
                PriceDaily(
                    ticker=ticker,
                    date=day,
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=close,
                    volume=1_000_000,
                )
            )
    await db_session.commit()
    matrix, kept = await _price_matrix(db_session, [f"T{i}" for i in range(30)])
    assert len(kept) == 30
    assert matrix.shape == (30, 24)
    # The caller's exact indexing pattern must not raise.
    _ = matrix[list(range(30))]


async def _seed_holiday_calendars(db_session: AsyncSession) -> None:
    """Two tickers with different trading calendars (US vs EU holidays)."""
    base = date.today()
    # US-only holiday on day -10; EU-only holiday on day -5.
    us_holiday = base - timedelta(days=10)
    eu_holiday = base - timedelta(days=5)
    for ticker in ("US", "EU"):
        db_session.add(Company(ticker=ticker, name=ticker, currency="USD"))
        for offset in range(30):
            day = base - timedelta(days=offset)
            if day in (us_holiday, eu_holiday):
                continue  # each exchange closes on its own holiday
            close = Decimal(str(100 + offset * 0.1))
            db_session.add(
                PriceDaily(
                    ticker=ticker,
                    date=day,
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=close,
                    volume=1_000_000,
                )
            )
    await db_session.commit()


async def test_price_matrix_aligns_on_holiday_intersection(
    db_session: AsyncSession,
) -> None:
    """Tickers with different holiday calendars still align.

    Regression: alignment ran over the UNION of trading days, so one
    exchange's holiday made every other ticker "missing" a day and the
    whole pool was dropped (empty covariance → 422 on optimize).
    """
    await _seed_holiday_calendars(db_session)
    matrix, kept = await _price_matrix(db_session, ["US", "EU"])
    assert kept == ["US", "EU"]
    # 30 days minus the two distinct holidays = 28 common days, minus one
    # more for the returns differencing = 27 observations.
    assert matrix.shape == (2, 27)


def test_historical_means_are_pulled_halfway_to_the_cross_sectional_mean() -> None:
    """A +80% trailing winner must not dominate μ: sample means are noisy (§4.4)."""
    import numpy as np
    from app.portfolio.service import shrink_historical_mean

    hist = np.array([0.80, 0.10, 0.00, -0.10])

    shrunk = shrink_historical_mean(hist)

    assert shrunk == pytest.approx([0.50, 0.15, 0.10, 0.05])  # mean 0.20
    assert shrunk.mean() == pytest.approx(hist.mean())


async def test_a_short_history_ticker_does_not_shrink_everyone_elses_window(
    db_session: AsyncSession,
) -> None:
    """One recent IPO must not cut the covariance window of the whole pool to 20 days."""
    base = date.today()
    for ticker, days in (("LONG1", 300), ("LONG2", 300), ("IPO", 25)):
        db_session.add(Company(ticker=ticker, name=ticker, currency="USD"))
        for offset in range(days):
            close = Decimal(str(100 + (offset % 9) + (1 if ticker == "LONG2" else 0)))
            db_session.add(
                PriceDaily(
                    ticker=ticker,
                    date=base - timedelta(days=offset),
                    open=close,
                    high=close,
                    low=close,
                    close=close,
                    adj_close=close,
                    volume=1,
                )
            )
    await db_session.commit()

    matrix, kept = await _price_matrix(db_session, ["LONG1", "LONG2", "IPO"])

    assert kept == ["LONG1", "LONG2"]
    assert matrix.shape[1] >= 250
