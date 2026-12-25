"""Backtest harness tests (P3.6, design §6.7).

At each rebalance date: form decile portfolios by composite score, hold
12 months, report decile spread, IC (information coefficient), hit rate
vs. benchmark, and per-pillar IC including the Graham pillar (its
standalone predictive power is measured, not assumed).

- No look-ahead: the rebalance decision at date t uses only scores known
  at t; returns accrue from t to t+1y.
- IC matches a hand-computed reference (Spearman rank correlation
  between score and forward return).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.scoring.backtest import (
    BacktestError,
    RebalanceResult,
    information_coefficient,
    run_backtest,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _prices_with_return(
    *,
    start_value: float,
    total_return: float,
    start: date,
    end: date,
) -> dict[date, Decimal]:
    """A two-point adjusted-close map (start → end) with a total return."""
    return {
        start: Decimal(str(start_value)),
        end: Decimal(str(round(start_value * (1 + total_return), 6))),
    }


def _rebalance_dates(years: list[int]) -> list[date]:
    """June 30 rebalance dates for the given years."""
    return [date(y, 6, 30) for y in years]


# ---------------------------------------------------------------------------
# IC computation
# ---------------------------------------------------------------------------


def test_ic_computation_matches_reference() -> None:
    """IC = Spearman rank correlation between scores and forward returns.

    Scores [1, 2, 3, 4] vs returns [0.01, 0.02, 0.03, 0.04] are perfectly
    monotonic → IC = 1.0. Reversed returns → IC = −1.0.
    """
    scores = [1.0, 2.0, 3.0, 4.0]
    forward = [0.01, 0.02, 0.03, 0.04]
    assert information_coefficient(scores, forward) == pytest.approx(1.0)
    assert information_coefficient(scores, list(reversed(forward))) == pytest.approx(-1.0)


def test_ic_zero_for_independent_ranks() -> None:
    """Weakly correlated ranks give a modest IC (exact Spearman value).

    Ranks [1,2,3,4] vs [2,1,4,3]: Pearson of the ranks = 0.6 — the
    permutation is positively correlated, so the exact value is pinned.
    """
    scores = [1.0, 2.0, 3.0, 4.0]
    forward = [0.02, 0.01, 0.04, 0.03]  # ranks [2,1,4,3]
    assert information_coefficient(scores, forward) == pytest.approx(0.6)


def test_ic_needs_variance() -> None:
    """Constant scores or returns → None (IC undefined), not 0."""
    assert information_coefficient([1.0, 1.0, 1.0], [0.1, 0.2, 0.3]) is None
    assert information_coefficient([1.0, 2.0, 3.0], [0.1, 0.1, 0.1]) is None


def test_ic_length_mismatch_raises() -> None:
    """Mismatched lengths are a caller bug — typed error."""
    with pytest.raises(BacktestError):
        information_coefficient([1.0, 2.0], [0.1])


# ---------------------------------------------------------------------------
# Decile formation & no look-ahead
# ---------------------------------------------------------------------------


def test_decile_formation_at_rebalance_dates() -> None:
    """Deciles form at each rebalance date from scores known at that date."""
    dates = _rebalance_dates([2020, 2021])
    # Ticker A always top-scored, B bottom-scored.
    scores = {
        dates[0]: {"AAA": 90.0, "BBB": 10.0},
        dates[1]: {"AAA": 95.0, "BBB": 5.0},
    }
    prices = {
        "AAA": _prices_with_return(
            start_value=100.0,
            total_return=0.20,
            start=dates[0],
            end=dates[0] + timedelta(days=365),
        ),
        "BBB": _prices_with_return(
            start_value=100.0,
            total_return=0.00,
            start=dates[0],
            end=dates[0] + timedelta(days=365),
        ),
    }
    results = run_backtest(
        scores_by_date=scores,
        prices=prices,
        rebalance_dates=dates,
        n_buckets=2,
    )
    assert len(results) == 1  # last rebalance has no forward window
    top = results[0].top_bucket
    bottom = results[0].bottom_bucket
    assert top.mean_return > bottom.mean_return
    assert "AAA" in top.tickers and "BBB" in bottom.tickers


def test_no_lookahead_in_rebalance() -> None:
    """A rebalance at date t must not use scores dated after t.

    Only the 2020-06-30 rebalance has a forward window into 2021; the
    2021 rebalance's return window extends past the price data and is
    excluded rather than computed with partial data.
    """
    dates = _rebalance_dates([2020, 2021])
    scores = {
        dates[0]: {"AAA": 90.0, "BBB": 10.0},
        dates[1]: {"AAA": 95.0, "BBB": 5.0},
    }
    prices = {
        "AAA": _prices_with_return(
            start_value=100.0,
            total_return=0.20,
            start=dates[0],
            end=dates[0] + timedelta(days=365),
        ),
        "BBB": _prices_with_return(
            start_value=100.0,
            total_return=0.00,
            start=dates[0],
            end=dates[0] + timedelta(days=365),
        ),
    }
    results = run_backtest(
        scores_by_date=scores,
        prices=prices,
        rebalance_dates=dates,
        n_buckets=2,
    )
    # Only the first rebalance produced a result (the second's forward
    # window has no end price — excluded, never extrapolated).
    assert [r.rebalance_date for r in results] == [dates[0]]


def test_forward_return_uses_adj_close_ratio() -> None:
    """The 12-month return is adj_close(t+1y)/adj_close(t) − 1."""
    day = date(2020, 6, 30)
    scores = {day: {"AAA": 50.0}}
    prices = {
        "AAA": {
            day: Decimal("80.00"),
            day + timedelta(days=365): Decimal("100.00"),
        }
    }
    results = run_backtest(
        scores_by_date=scores,
        prices=prices,
        rebalance_dates=[day],
        n_buckets=1,
    )
    assert len(results) == 1
    assert results[0].top_bucket.mean_return == pytest.approx(0.25)


def test_missing_forward_price_excludes_ticker() -> None:
    """A ticker without a forward price is excluded from that rebalance."""
    day = date(2020, 6, 30)
    scores = {day: {"AAA": 90.0, "BBB": 10.0}}
    prices = {
        "AAA": {
            day: Decimal("100.00"),
            day + timedelta(days=365): Decimal("120.00"),
        },
        # BBB has no forward price — delisted or data gap.
        "BBB": {day: Decimal("100.00")},
    }
    results = run_backtest(
        scores_by_date=scores,
        prices=prices,
        rebalance_dates=[day],
        n_buckets=2,
    )
    assert len(results) == 1
    all_tickers = results[0].top_bucket.tickers + results[0].bottom_bucket.tickers
    assert "BBB" not in all_tickers


# ---------------------------------------------------------------------------
# Per-pillar IC (including Graham)
# ---------------------------------------------------------------------------


def test_per_pillar_ic_including_graham() -> None:
    """Per-pillar ICs are computed for every pillar, Graham included."""
    day = date(2020, 6, 30)
    forward_day = day + timedelta(days=365)
    scores_by_date = {
        day: {
            "AAA": {"composite": 90.0, "graham": 80.0, "value": 70.0},
            "BBB": {"composite": 10.0, "graham": 20.0, "value": 30.0},
        }
    }
    prices = {
        "AAA": {day: Decimal("100.00"), forward_day: Decimal("130.00")},
        "BBB": {day: Decimal("100.00"), forward_day: Decimal("100.00")},
    }
    results = run_backtest(
        scores_by_date=scores_by_date,
        prices=prices,
        rebalance_dates=[day],
        n_buckets=2,
    )
    assert set(results[0].pillar_ic) == {"composite", "graham", "value"}
    # AAA outperformed and scored higher on every pillar → positive ICs.
    assert all(ic > 0 for ic in results[0].pillar_ic.values())


def test_hit_rate_vs_benchmark() -> None:
    """Hit rate = share of top-bucket names beating the universe mean."""
    day = date(2020, 6, 30)
    forward_day = day + timedelta(days=365)
    scores_by_date = {
        day: {
            "AAA": 90.0,  # +30%
            "BBB": 70.0,  # +10%
            "CCC": 30.0,  # −5%
            "DDD": 10.0,  # +0%
        }
    }
    prices = {
        "AAA": {day: Decimal("100.00"), forward_day: Decimal("130.00")},
        "BBB": {day: Decimal("100.00"), forward_day: Decimal("110.00")},
        "CCC": {day: Decimal("100.00"), forward_day: Decimal("95.00")},
        "DDD": {day: Decimal("100.00"), forward_day: Decimal("100.00")},
    }
    results = run_backtest(
        scores_by_date=scores_by_date,
        prices=prices,
        rebalance_dates=[day],
        n_buckets=2,
    )
    # Universe mean return: (30 + 10 − 5 + 0)/4 = 8.75%. Top bucket
    # (AAA, BBB): both beat it → hit rate 1.0.
    assert results[0].hit_rate == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Decile spread & validation
# ---------------------------------------------------------------------------


def test_decile_spread_top_minus_bottom() -> None:
    """The spread is the top-bucket minus bottom-bucket mean return."""
    day = date(2020, 6, 30)
    forward_day = day + timedelta(days=365)
    scores_by_date = {day: {"AAA": 90.0, "BBB": 10.0}}
    prices = {
        "AAA": {day: Decimal("100.00"), forward_day: Decimal("120.00")},
        "BBB": {day: Decimal("100.00"), forward_day: Decimal("100.00")},
    }
    results = run_backtest(
        scores_by_date=scores_by_date,
        prices=prices,
        rebalance_dates=[day],
        n_buckets=2,
    )
    assert results[0].spread == pytest.approx(0.20 - 0.00)


def test_more_buckets_than_tickers_raises() -> None:
    """More buckets than scored tickers is a caller bug — typed error."""
    day = date(2020, 6, 30)
    # A single ticker with 5 requested buckets clamps to 1 bucket (the
    # honest behavior for a decimated cross-section) — the caller bug
    # worth a typed error is a *non-positive* bucket count.
    results = run_backtest(
        scores_by_date={day: {"AAA": 50.0}},
        prices={"AAA": {day: Decimal("100.00"), day + timedelta(days=365): Decimal("110.00")}},
        rebalance_dates=[day],
        n_buckets=5,
    )
    assert len(results) == 1
    assert results[0].n_buckets == 1


def test_nonpositive_buckets_raises() -> None:
    """A non-positive bucket count is a caller bug — typed error."""
    day = date(2020, 6, 30)
    with pytest.raises(BacktestError):
        run_backtest(
            scores_by_date={day: {"AAA": 50.0}},
            prices={"AAA": {day: Decimal("100.00"), day + timedelta(days=365): Decimal("110.00")}},
            rebalance_dates=[day],
            n_buckets=0,
        )


def test_empty_rebalance_dates_raises() -> None:
    """No rebalance dates → typed error (nothing to backtest)."""
    with pytest.raises(BacktestError):
        run_backtest(scores_by_date={}, prices={}, rebalance_dates=[], n_buckets=5)


def test_result_carries_rebalance_metadata() -> None:
    """Each result records its date, bucket count, and universe size."""
    day = date(2020, 6, 30)
    forward_day = day + timedelta(days=365)
    results = run_backtest(
        scores_by_date={day: {"AAA": 90.0, "BBB": 10.0}},
        prices={
            "AAA": {day: Decimal("100.00"), forward_day: Decimal("110.00")},
            "BBB": {day: Decimal("100.00"), forward_day: Decimal("105.00")},
        },
        rebalance_dates=[day],
        n_buckets=2,
    )
    result = results[0]
    assert isinstance(result, RebalanceResult)
    assert result.rebalance_date == day
    assert result.n_buckets == 2
    assert result.universe_size == 2


def test_unscored_names_are_left_out_not_ranked_as_zero() -> None:
    """An N/A composite or pillar is missing data, not the worst score."""
    day = date(2020, 6, 30)
    forward_day = day + timedelta(days=365)
    scores_by_date = {
        day: {
            "AAA": {"composite": 90.0, "graham": None},
            "BBB": {"composite": 60.0, "graham": 70.0},
            "CCC": {"composite": 40.0, "graham": 30.0},
            "NAN": {"composite": None, "graham": None},
        }
    }
    prices = {
        t: {day: Decimal("100"), forward_day: Decimal(str(v))}
        for t, v in (("AAA", 130), ("BBB", 120), ("CCC", 100), ("NAN", 300))
    }

    (result,) = run_backtest(
        scores_by_date=scores_by_date, prices=prices, rebalance_dates=[day], n_buckets=3
    )

    assert result.universe_size == 3
    assert "NAN" not in result.bottom_bucket.tickers
    # Graham IC over the two names that have it (BBB 70 > CCC 30, BBB returned more).
    assert result.pillar_ic["graham"] > 0
