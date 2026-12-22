"""Score normalization (P2.1, design §6.7).

Pure functions — no I/O. All pillar raw values are cross-sectionally
normalized to a 0–100 scale before aggregation.
"""

from __future__ import annotations

import math

# Winsorization bounds (design §6.6/§6.7: 1st/99th percentile).
_DEFAULT_LOWER_PCT = 1.0
_DEFAULT_UPPER_PCT = 99.0


def _percentile(sorted_series: list[float], pct: float) -> float:
    """Nearest-rank percentile of an ascending series.

    Uses the nearest-rank method (ceil) so the 1st percentile of a 100-point
    series is the minimum itself — winsorizing then clips only genuine
    outliers, not the first interior observation.
    """
    if not sorted_series:
        message = "percentile of empty series"
        raise ValueError(message)
    if len(sorted_series) == 1:
        return sorted_series[0]
    rank = max(1, math.ceil((pct / 100.0) * len(sorted_series)))
    return sorted_series[rank - 1]


def winsorize(
    series: list[float],
    *,
    lower: float = _DEFAULT_LOWER_PCT,
    upper: float = _DEFAULT_UPPER_PCT,
) -> list[float]:
    """Clip series values to the [lower, upper] percentile bounds.

    Args:
        series: Raw values (any order).
        lower: Lower percentile bound (default 1st).
        upper: Upper percentile bound (default 99th).

    Returns:
        A new list of the same length with out-of-bound values clipped.
    """
    if not series:
        return []
    ordered = sorted(series)
    low_bound = _percentile(ordered, lower)
    high_bound = _percentile(ordered, upper)
    return [min(max(value, low_bound), high_bound) for value in series]


def percentile_normalize(series: list[float], value: float) -> float:
    """Percentile of ``value`` within ``series``, scaled to 0–100.

    Uses the midpoint convention: ``pct = (below + 0.5·equal) / n`` — the
    series minimum maps to a small positive value, the maximum to just
    under 100, and the median of an odd-sized series to exactly 50.

    Args:
        series: The cross-section to rank against.
        value: The value to place.

    Returns:
        0–100 percentile score.
    """
    if not series:
        message = "cannot normalize against an empty series"
        raise ValueError(message)
    below = sum(1 for other in series if other < value)
    equal = sum(1 for other in series if other == value)
    return ((below + 0.5 * equal) / len(series)) * 100.0
