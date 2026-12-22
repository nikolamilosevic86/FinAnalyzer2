"""Derived price indicators (design §5.3 job 2, §6.2).

Pure functions over price history — no I/O. All financial quantities carry
their units in the docstring:

- SMA50/SMA200: simple moving averages of the close (price units).
- 52w range: min/max close over the last 252 trading days (price units).
- Momentum: total return over 6m/12m (decimal fraction, e.g. 0.13 = +13%).
- Annualized volatility: sample sd (ddof=1) of daily simple returns times
  sqrt(252) (decimal fraction, e.g. 0.25 = 25%/year).

Every function returns ``None`` when the window is not covered — a missing
indicator must never silently degrade to a wrong value (design §4.3).
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal, getcontext

# Decimal precision for exact SMA/range arithmetic.
getcontext().prec = 28

_TRADING_DAYS_PER_YEAR = 252
_DAYS_PER_MONTH = 30
_MIN_VOL_OBSERVATIONS = 20

# A (date, close) observation over daily price history.
PricePoint = tuple[date, Decimal]


def sma(closes: list[Decimal], window: int) -> Decimal | None:
    """Simple moving average of the last ``window`` closes.

    Args:
        closes: Close prices, oldest first.
        window: Number of observations to average (e.g. 50, 200).

    Returns:
        The SMA in price units, or ``None`` if fewer than ``window``
        observations exist.
    """
    if len(closes) < window:
        return None
    tail = closes[-window:]
    return sum(tail) / Decimal(window)


def week_52_range(series: list[PricePoint]) -> tuple[Decimal, Decimal] | None:
    """52-week high/low of the close over the last 252 trading days.

    Args:
        series: (date, close) pairs, oldest first.

    Returns:
        ``(high, low)`` in price units, or ``None`` if the series is empty.
    """
    if not series:
        return None
    window = [close for _, close in series[-_TRADING_DAYS_PER_YEAR:]]
    return max(window), min(window)


def momentum(series: list[PricePoint], months: int) -> float | None:
    """Total-return momentum over the trailing lookback window.

    Args:
        series: (date, close) pairs, oldest first.
        months: Lookback in months (6 or 12 in the design; any positive int
            accepted — the window is ``months * 30`` calendar days).

    Returns:
        Total return as a decimal fraction (0.13 = +13%), or ``None`` when
        the series does not reach back to the window's cutoff date.
    """
    if len(series) < 2:
        return None
    end_date = series[-1][0]
    cutoff = end_date - timedelta(days=months * _DAYS_PER_MONTH)
    if series[0][0] > cutoff:
        # The series does not reach back to the window's cutoff — a partial
        # window would understate the move, so the momentum is undefined.
        return None
    baseline = next((close for day, close in series if day >= cutoff), None)
    if baseline is None or baseline == 0:
        return None
    latest = series[-1][1]
    return float(latest / baseline - 1)


def annualized_volatility(series: list[PricePoint]) -> float | None:
    """Annualized volatility of daily returns (decimal fraction).

    Sample standard deviation (ddof=1) of daily simple returns over the
    last 252 observations, scaled by sqrt(252). E.g. 0.25 = 25%/year —
    the risk-band input (design §4.2) and Risk pillar input (§6.2).

    Args:
        series: (date, close) pairs, oldest first.

    Returns:
        Annualized volatility as a decimal fraction, or ``None`` when
        fewer than 20 return observations exist.
    """
    if len(series) < _MIN_VOL_OBSERVATIONS + 1:
        return None
    window = series[-(_TRADING_DAYS_PER_YEAR + 1) :]
    returns = [
        float(window[i][1] / window[i - 1][1] - 1)
        for i in range(1, len(window))
        if window[i - 1][1] != 0
    ]
    if len(returns) < _MIN_VOL_OBSERVATIONS:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(_TRADING_DAYS_PER_YEAR)
