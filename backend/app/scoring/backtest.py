"""Backtest harness (P3.6, design §6.7).

At each rebalance date: form equal-weight buckets (deciles by default)
from composite scores known at that date, hold 12 months, and report:

- **Decile spread**: top-bucket minus bottom-bucket mean return.
- **IC** (information coefficient): Spearman rank correlation between
  scores and forward returns — per bucket set and **per pillar**
  (including the Graham pillar: its standalone predictive power is
  measured, not assumed).
- **Hit rate**: share of top-bucket names beating the universe mean.

**No look-ahead**: the rebalance decision at date t uses only scores
dated t; forward returns come from adjusted closes at t → t+1y. A ticker
without a forward price is excluded from that rebalance (never
extrapolated). The harness is CLI-only (decision 6 — no UI).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

# Forward holding period (design §6.7: 12-month hold).
_FORWARD_DAYS = 365
# Tolerance when matching the forward bar (markets close on weekends).
_FORWARD_TOLERANCE_DAYS = 14


class BacktestError(ValueError):
    """The backtest cannot run with the given inputs."""


@dataclass(frozen=True)
class Bucket:
    """One formed bucket (e.g. a decile) at one rebalance."""

    tickers: list[str]
    mean_return: float


@dataclass(frozen=True)
class RebalanceResult:
    """Outcome of one rebalance date."""

    rebalance_date: date
    n_buckets: int
    universe_size: int
    top_bucket: Bucket
    bottom_bucket: Bucket
    # Top-bucket minus bottom-bucket mean return.
    spread: float
    # Share of top-bucket names beating the universe mean return.
    hit_rate: float
    # Pillar → IC (Spearman rank correlation with forward returns).
    pillar_ic: dict[str, float] = field(default_factory=dict)
    # Composite-score IC for the whole cross-section.
    ic: float | None = None


def _rank(values: list[float]) -> list[float]:
    """Average ranks (ties get the mean of their positions)."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        average = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = average
        i = j + 1
    return ranks


def _pearson(x: list[float], y: list[float]) -> float | None:
    """Pearson correlation; None when either series has no variance."""
    n = len(x)
    if n < 2:
        return None
    mean_x = sum(x) / n
    mean_y = sum(y) / n
    cov = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y, strict=True))
    var_x = sum((a - mean_x) ** 2 for a in x)
    var_y = sum((b - mean_y) ** 2 for b in y)
    if var_x == 0 or var_y == 0:
        return None
    return float(cov / (var_x**0.5 * var_y**0.5))


def information_coefficient(scores: list[float], forward_returns: list[float]) -> float | None:
    """Spearman rank IC between scores and forward returns.

    Args:
        scores: Composite (or pillar) scores at the rebalance date.
        forward_returns: The aligned 12-month forward returns.

    Returns:
        The IC in [−1, 1], or None when either series is constant
        (the correlation is undefined — reported as None, never 0).

    Raises:
        BacktestError: When the input lengths differ.
    """
    if len(scores) != len(forward_returns):
        raise BacktestError(
            f"scores ({len(scores)}) and returns ({len(forward_returns)}) must have the same length"
        )
    if len(scores) < 2:
        return None
    return _pearson(_rank(scores), _rank(forward_returns))


def _forward_return(
    series: dict[date, Decimal],
    *,
    rebalance_date: date,
) -> float | None:
    """Adjusted-close total return over the 12-month holding window."""
    base = series.get(rebalance_date)
    if base is None or base <= 0:
        return None
    forward_day = rebalance_date + timedelta(days=_FORWARD_DAYS)
    forward = next(
        (
            value
            for day, value in sorted(series.items())
            if forward_day <= day <= forward_day + timedelta(days=_FORWARD_TOLERANCE_DAYS)
        ),
        None,
    )
    if forward is None or forward <= 0:
        return None
    return float(forward) / float(base) - 1


def _flatten_scores(scores: Any) -> float | None:
    """The composite score from a scalar or pillar-dict row (None = not scored)."""
    if isinstance(scores, dict):
        composite = scores.get("composite")
        return float(composite) if composite is not None else None
    return None if scores is None else float(scores)


def run_backtest(
    *,
    scores_by_date: dict[date, Any],
    prices: dict[str, dict[date, Decimal]],
    rebalance_dates: list[date],
    n_buckets: int,
) -> list[RebalanceResult]:
    """Run the decile-portfolio backtest (design §6.7).

    Args:
        scores_by_date: Rebalance date → ticker → composite score, or
            ticker → pillar-dict (``composite`` key used for buckets,
            every pillar's IC computed).
        prices: Ticker → (date → adjusted close).
        rebalance_dates: The dates to rebalance (chronological).
        n_buckets: Number of equal-count buckets (10 = deciles).

    Returns:
        One :class:`RebalanceResult` per rebalance date that has a full
        forward window; dates whose window extends past the price data
        are excluded (no partial-window results, no look-ahead).

    Raises:
        BacktestError: When there are no rebalance dates or a date has
            more buckets than scored tickers.
    """
    if not rebalance_dates:
        raise BacktestError("no rebalance dates to backtest")
    if n_buckets < 1:
        raise BacktestError(f"n_buckets must be ≥ 1, got {n_buckets}")

    results: list[RebalanceResult] = []
    for rebalance_date in rebalance_dates:
        date_scores = scores_by_date.get(rebalance_date)
        if not date_scores:
            continue

        # Forward returns per ticker (excludes names without a forward
        # price — delisted or data gap; never extrapolated).
        returns: dict[str, float] = {}
        for ticker in date_scores:
            if _flatten_scores(date_scores[ticker]) is None:
                continue  # an N/A composite is missing data, not the lowest score
            series = prices.get(ticker, {})
            forward = _forward_return(series, rebalance_date=rebalance_date)
            if forward is not None:
                returns[ticker] = forward
        if len(returns) == 0:
            continue  # no forward window at all (e.g. the last date)
        # Buckets form over the survivors; a decimated cross-section
        # (delistings, data gaps) yields fewer buckets than requested —
        # the honest behavior vs dropping the whole rebalance.
        effective_buckets = min(n_buckets, len(returns))

        scored = sorted(returns, key=lambda ticker: _flatten_scores(date_scores[ticker]) or 0.0)
        bucket_size = len(scored) // effective_buckets
        buckets: list[Bucket] = []
        for bucket_index in range(effective_buckets):
            start = bucket_index * bucket_size
            end = start + bucket_size if bucket_index < effective_buckets - 1 else len(scored)
            members = scored[start:end]
            buckets.append(
                Bucket(
                    tickers=members,
                    mean_return=sum(returns[t] for t in members) / len(members),
                )
            )

        top = buckets[-1]
        bottom = buckets[0]
        universe_mean = sum(returns.values()) / len(returns)
        hit_rate = sum(1 for t in top.tickers if returns[t] > universe_mean) / len(top.tickers)

        # ICs: composite + every pillar present in the score rows.
        forward_list = [returns[t] for t in scored]
        composite_scores = [_flatten_scores(date_scores[t]) or 0.0 for t in scored]
        ic = information_coefficient(composite_scores, forward_list)
        pillar_ic: dict[str, float] = {}
        first_row = next(iter(date_scores.values()))
        if isinstance(first_row, dict):
            for pillar in first_row:
                # Each pillar's IC uses only the names that have that pillar (N/A ≠ 0).
                present = [t for t in scored if date_scores[t].get(pillar) is not None]
                if len(present) < 2:  # noqa: PLR2004 - a rank correlation needs two names
                    continue
                pillar_value = information_coefficient(
                    [float(date_scores[t][pillar]) for t in present],
                    [returns[t] for t in present],
                )
                if pillar_value is not None:
                    pillar_ic[pillar] = pillar_value

        results.append(
            RebalanceResult(
                rebalance_date=rebalance_date,
                n_buckets=effective_buckets,
                universe_size=len(scored),
                top_bucket=top,
                bottom_bucket=bottom,
                spread=top.mean_return - bottom.mean_return,
                hit_rate=hit_rate,
                pillar_ic=pillar_ic,
                ic=ic,
            )
        )
    return results
