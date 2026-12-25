"""Walk-forward validation tests (features-v2, design §6.1).

- Label: 1-year total return ≥ 10% (the paper's label).
- Expanding window by test year with a 12-month embargo: a training row's label
  window must end before the first test month starts — otherwise the model is
  graded on returns it partly saw.
- AUC is measured within each month (stocks ranked against each other on the same
  date) and averaged; the top-minus-bottom decile return spread is reported too.
- Missing values reach the model as NaN (never 0).
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest
from app.ml.train import (
    LABEL_THRESHOLD,
    TrainError,
    is_positive,
    leaf_size,
    make_model,
    top_bottom_spread,
    walk_forward,
    within_month_auc,
)


def _panel(years: range, per_month: int = 40, seed: int = 3, signal: float = 1.0):
    """Synthetic monthly panel: feature 0 drives the forward return when ``signal`` > 0."""
    rng = np.random.default_rng(seed)
    dates, rows, returns = [], [], []
    for year in years:
        for month in range(1, 13):
            for _ in range(per_month):
                x = rng.normal(size=3)
                dates.append(date(year, month, 28))
                rows.append(x)
                returns.append(0.08 + signal * 0.2 * x[0] + rng.normal(scale=0.05))
    return np.array(rows), np.array(returns), dates


def test_label_is_a_return_of_at_least_ten_percent() -> None:
    assert LABEL_THRESHOLD == 0.10
    assert is_positive(np.array([0.0999, 0.10, 0.5])).tolist() == [0, 1, 1]


def test_leaf_size_is_fifty_rows_but_shrinks_for_tiny_training_sets() -> None:
    assert leaf_size(1_000_000) == 50
    assert leaf_size(200) == 20
    assert leaf_size(10) == 5


def test_model_accepts_missing_values() -> None:
    x = np.array([[np.nan, 1.0], [0.5, np.nan], [1.0, 2.0], [2.0, 3.0]] * 10)
    y = np.array([0, 1, 0, 1] * 10)

    proba = make_model(len(y), n_estimators=5).fit(x, y).predict_proba(x)

    assert proba.shape == (40, 2)


def test_walk_forward_embargo_keeps_label_windows_out_of_the_test_year() -> None:
    x, returns, dates = _panel(range(2010, 2017))

    folds = walk_forward(x, returns, dates, n_estimators=10, min_train_years=3)

    first = folds[0]
    assert first.metrics.test_year == 2014
    # Labels of 2012 rows end in 2013 (before 2014 starts); 2013 rows would leak.
    assert first.train_end == date(2012, 12, 28)
    assert all(d.year == 2014 for d in first.test_dates)
    assert [f.metrics.test_year for f in folds] == [2014, 2015, 2016]


def test_walk_forward_learns_a_real_signal() -> None:
    x, returns, dates = _panel(range(2010, 2017))

    folds = walk_forward(x, returns, dates, n_estimators=25, min_train_years=3)

    assert all(f.metrics.auc is not None and f.metrics.auc > 0.75 for f in folds)
    assert all(f.metrics.top_bottom_spread is not None for f in folds)
    assert all((f.metrics.top_bottom_spread or 0) > 0.2 for f in folds)
    assert folds[0].metrics.months == 12


def test_walk_forward_on_noise_is_close_to_a_coin_flip() -> None:
    x, returns, dates = _panel(range(2010, 2017), signal=0.0)

    folds = walk_forward(x, returns, dates, n_estimators=25, min_train_years=3)
    mean_auc = float(np.mean([f.metrics.auc for f in folds]))

    assert mean_auc == pytest.approx(0.5, abs=0.06)


def test_walk_forward_needs_enough_years() -> None:
    x, returns, dates = _panel(range(2020, 2023))

    with pytest.raises(TrainError):
        walk_forward(x, returns, dates, n_estimators=5, min_train_years=3)


def test_walk_forward_rejects_misaligned_inputs() -> None:
    x, returns, dates = _panel(range(2010, 2016))

    with pytest.raises(TrainError):
        walk_forward(x, returns[:-1], dates, n_estimators=5)


def test_within_month_auc_ranks_stocks_on_the_same_date() -> None:
    """Pooled AUC would reward predicting which *month* was good; within-month does not."""
    dates = [date(2020, 1, 31)] * 4 + [date(2020, 2, 29)] * 4
    y = np.array([0, 0, 1, 1, 0, 0, 1, 1])
    scores = np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8])

    assert within_month_auc(y, scores, dates) == pytest.approx(1.0)


def test_within_month_auc_skips_single_class_months() -> None:
    dates = [date(2020, 1, 31)] * 2 + [date(2020, 2, 29)] * 2
    y = np.array([1, 1, 0, 1])
    scores = np.array([0.9, 0.1, 0.2, 0.8])

    assert within_month_auc(y, scores, dates) == pytest.approx(1.0)
    assert within_month_auc(np.array([1, 1]), np.array([0.2, 0.3]), dates[:2]) is None


def test_top_bottom_spread_is_the_return_gap_of_the_extreme_deciles() -> None:
    dates = [date(2020, 1, 31)] * 20
    scores = np.arange(20, dtype=float)
    returns = np.array([-0.1] * 2 + [0.0] * 16 + [0.3] * 2)

    assert top_bottom_spread(returns, scores, dates) == pytest.approx(0.4)
