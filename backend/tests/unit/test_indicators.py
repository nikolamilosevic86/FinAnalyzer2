"""Derived price-indicator tests (P1.1) — golden reference values.

The golden series: 400 closes starting at 100, alternating daily returns
+0.2% / 0.0%. Analytic checks (exact Decimal arithmetic):

- SMA50/200 over the tail windows
- 52w window = last 252 points
- 6m momentum = c[-1]/c[cutoff(180d)] - 1 = 1.002^90 - 1 (90 up-steps in
  180 calendar days)
- 12m momentum = c[-1]/c[cutoff(360d)] - 1 = 1.002^180 - 1 (180 up-steps
  in 360 calendar days)
- annualized vol = daily sd (ddof=1) * sqrt(252); with alternating
  0.002/0 returns the daily mean is 0.001 and sd = 0.001*sqrt(252/251)
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.indicators import (
    annualized_volatility,
    momentum,
    sma,
    week_52_range,
)

# Analytic golden values (computed with Decimal, 28-digit precision).
_GOLDEN = {
    "sma50": Decimal("145.4598312277897337896399869"),
    "sma200": Decimal("135.1700620437505317323768434"),
    "high52": Decimal("149.1228881223059442071815448"),
    "low52": Decimal("115.9341529586760054368492877"),
    "mom6": Decimal("0.197002170240459910744902862"),
    "mom12": Decimal("0.432814195560370969977131044"),
    "vol": Decimal("0.01590609895806463980142913389"),
}


def _golden_closes() -> list[Decimal]:
    """The 400-point golden series."""
    closes = [Decimal(100)]
    for i in range(1, 400):
        step = Decimal("0.002") if i % 2 == 1 else Decimal(0)
        closes.append(closes[-1] * (1 + step))
    return closes


def _golden_series() -> list[tuple[date, Decimal]]:
    """The golden series as (date, close) pairs ending 2026-12-18."""
    closes = _golden_closes()
    end = date(2026, 12, 18)
    return [(end - timedelta(days=len(closes) - 1 - i), c) for i, c in enumerate(closes)]


def test_sma_matches_reference_values() -> None:
    """SMA50/200 on the golden series match the analytic values."""
    closes = _golden_closes()
    assert sma(closes, 50) == _GOLDEN["sma50"]
    assert sma(closes, 200) == _GOLDEN["sma200"]


def test_sma_requires_window_points() -> None:
    """Fewer points than the window returns None (not a wrong average)."""
    closes = _golden_closes()
    assert sma(closes, 401) is None
    assert sma([], 50) is None


def test_week_52_range_matches_reference() -> None:
    """52w high/low over the last 252 points match the analytic values."""
    high, low = week_52_range(_golden_series())
    assert high == _GOLDEN["high52"]
    assert low == _GOLDEN["low52"]


def test_momentum_6m_12m_match_reference() -> None:
    """6m/12m total-return momentum matches the analytic calendar-window values."""
    series = _golden_series()
    assert momentum(series, months=6) == pytest.approx(float(_GOLDEN["mom6"]), rel=1e-12)
    assert momentum(series, months=12) == pytest.approx(float(_GOLDEN["mom12"]), rel=1e-12)


def test_momentum_needs_full_window() -> None:
    """Momentum returns None when the series starts after the cutoff.

    A 20-point series spans only ~19 calendar days, far short of the 180-day
    6-month window — the baseline date cannot reach the cutoff, so the
    momentum is undefined rather than computed over a partial window.
    """
    short = _golden_series()[:20]
    assert momentum(short, months=6) is None


def test_annualized_volatility_matches_reference() -> None:
    """Annualized vol (ddof=1, 252 trading days) matches the closed form."""
    vol = annualized_volatility(_golden_series())
    assert vol == pytest.approx(float(_GOLDEN["vol"]), rel=1e-12)


def test_annualized_volatility_needs_enough_points() -> None:
    """Too few observations returns None (never a fake 0)."""
    assert annualized_volatility(_golden_series()[:10]) is None
