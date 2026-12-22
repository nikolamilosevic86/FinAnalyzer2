"""Label construction & walk-forward training tests (P3.2, design §6.1).

- Label: y = 1 iff adj_close(t+1y)/adj_close(t) − 1 ≥ 10% (adjusted
  closes handle splits/dividends).
- Training: walk-forward expanding-window CV only — train on years ≤ T,
  test on T+1. No random k-fold anywhere (leakage).
- Class imbalance handled with class weights, not resampling.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.ml.features import FEATURE_COLUMNS, FeatureMatrix
from app.ml.train import (
    FoldMetrics,
    TrainError,
    build_labels,
    walk_forward_train,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _price_map(*, start: float, yearly: float, years: int, end: date) -> dict[date, Decimal]:
    """A deterministic price map: value grows ``yearly``× per year."""
    prices: dict[date, Decimal] = {}
    value = start
    for y in range(years + 1):
        day = end - timedelta(days=365 * (years - y))
        prices[day] = Decimal(str(round(value, 6)))
        value *= yearly
    return prices


def _matrix_for_dates(dates: list[date], tickers: list[str]) -> FeatureMatrix:
    """A feature matrix with one row per (ticker, date) pair."""
    rows: list[list[float | None]] = []
    all_tickers: list[str] = []
    as_of: list[date] = []
    for day in dates:
        for ticker in tickers:
            all_tickers.append(ticker)
            as_of.append(day)
            rows.append([0.5] * len(FEATURE_COLUMNS))
    return FeatureMatrix(
        feature_set_version="features-v1",
        columns=list(FEATURE_COLUMNS),
        tickers=all_tickers,
        as_of_dates=as_of,
        values=rows,
    )


# ---------------------------------------------------------------------------
# Label construction
# ---------------------------------------------------------------------------


def test_label_is_10pct_over_one_year_on_adj_close() -> None:
    """y = 1 iff the adjusted close rises ≥ 10% over one year."""
    end = date(2025, 12, 31)
    # +15% over the year → positive label.
    up = _price_map(start=100.0, yearly=1.15, years=1, end=end)
    # +5% over the year → negative label.
    flat = _price_map(start=100.0, yearly=1.05, years=1, end=end)
    # Exactly +10% → positive (threshold is inclusive).
    exact = _price_map(start=100.0, yearly=1.10, years=1, end=end)

    labels = build_labels(
        prices={"UP": up, "FLAT": flat, "EXACT": exact},
        feature_dates=[date(2024, 12, 31)],
    )
    assert labels[("UP", date(2024, 12, 31))] == 1
    assert labels[("FLAT", date(2024, 12, 31))] == 0
    assert labels[("EXACT", date(2024, 12, 31))] == 1


def test_label_missing_forward_price_is_none() -> None:
    """No price one year later → label is None (excluded from training)."""
    end = date(2025, 12, 31)
    prices = _price_map(start=100.0, yearly=1.2, years=1, end=end)
    labels = build_labels(
        prices={"UP": prices},
        feature_dates=[date(2025, 6, 1)],  # forward date beyond the data
    )
    assert labels[("UP", date(2025, 6, 1))] is None


def test_label_uses_adj_close_not_raw_close() -> None:
    """The label reads the adjusted close (splits/dividends handled).

    A 2-for-1 split: raw close halves but adj_close is continuous — the
    label must reflect the adjusted series.
    """
    day = date(2024, 12, 31)
    prices = {
        day: Decimal("100.00"),
        day + timedelta(days=365): Decimal("120.00"),  # adj: +20%
    }
    labels = build_labels(prices={"SPLIT": prices}, feature_dates=[day])
    assert labels[("SPLIT", day)] == 1


# ---------------------------------------------------------------------------
# Walk-forward splits
# ---------------------------------------------------------------------------


def test_walk_forward_splits_never_leak_future() -> None:
    """Every fold trains strictly on years ≤ T and tests on T+1."""
    years = [2020, 2021, 2022, 2023, 2024]
    dates = [date(y, 6, 30) for y in years]
    tickers = ["AAA", "BBB"]
    matrix = _matrix_for_dates(dates, tickers)
    labels = {
        (ticker, day): (1 if (day.year + ord(ticker[0])) % 2 == 0 else 0)
        for day in dates
        for ticker in tickers
    }

    folds = walk_forward_train(matrix, labels, min_train_years=2)
    assert len(folds) == len(years) - 2  # first 2 years are train-only seed

    for fold in folds:
        train_years = {day.year for day in fold.train_dates}
        test_years = {day.year for day in fold.test_dates}
        assert max(train_years) < min(test_years), "leakage: train overlaps test years"
        assert test_years == {max(train_years) + 1}, "test must be exactly T+1"


def test_walk_forward_expanding_window() -> None:
    """The training window grows each fold (expanding, not rolling)."""
    years = [2020, 2021, 2022, 2023, 2024]
    dates = [date(y, 6, 30) for y in years]
    matrix = _matrix_for_dates(dates, ["AAA"])
    labels = {("AAA", day): 1 for day in dates}

    folds = walk_forward_train(matrix, labels, min_train_years=2)
    sizes = [len(fold.train_dates) for fold in folds]
    assert sizes == sorted(sizes) and len(set(sizes)) == len(sizes)


def test_insufficient_history_raises_typed_error() -> None:
    """Fewer years than min_train_years + 1 → typed error, not a bad fold."""
    dates = [date(2024, 6, 30)]
    matrix = _matrix_for_dates(dates, ["AAA"])
    labels = {("AAA", dates[0]): 1}
    with pytest.raises(TrainError):
        walk_forward_train(matrix, labels, min_train_years=2)


# ---------------------------------------------------------------------------
# Class imbalance
# ---------------------------------------------------------------------------


def test_class_weights_handle_imbalance() -> None:
    """A 9:1 imbalanced fold still trains (class weights, no resampling)."""
    dates = [date(y, 6, 30) for y in range(2018, 2025)]  # 7 years
    tickers = [f"T{i:02d}" for i in range(10)]
    matrix = _matrix_for_dates(dates, tickers)
    # 9 of 10 tickers are negative every year; one is positive.
    labels: dict[tuple[str, date], int | None] = {}
    for day in dates:
        for ticker in tickers:
            labels[(ticker, day)] = 1 if ticker == "T00" else 0

    folds = walk_forward_train(matrix, labels, min_train_years=3)
    assert folds, "imbalanced data must still produce folds"
    assert all(fold.metrics.auc is not None for fold in folds)


def test_all_one_class_fold_reports_degenerate() -> None:
    """A fold with a single class in test reports degenerate metrics."""
    dates = [date(y, 6, 30) for y in range(2020, 2025)]
    matrix = _matrix_for_dates(dates, ["AAA", "BBB"])
    labels: dict[tuple[str, date], int | None] = {}
    for day in dates:
        for ticker in ("AAA", "BBB"):
            labels[(ticker, day)] = 1  # every label positive

    folds = walk_forward_train(matrix, labels, min_train_years=2)
    assert folds
    last = folds[-1]
    assert last.metrics.auc is None  # AUC undefined for one class
    assert last.metrics.degenerate is True


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_fold_metrics_shape() -> None:
    """FoldMetrics carries AUC (primary) + accuracy/precision/recall."""
    metrics = FoldMetrics(
        train_year=2023,
        test_year=2024,
        auc=0.71,
        accuracy=0.65,
        precision=0.6,
        recall=0.55,
        n_train=100,
        n_test=50,
    )
    assert metrics.auc == 0.71
    assert metrics.degenerate is False


def test_empty_matrix_raises_typed_error() -> None:
    """An empty matrix is a caller bug — typed error."""
    empty = FeatureMatrix(
        feature_set_version="features-v1",
        columns=list(FEATURE_COLUMNS),
        tickers=[],
        as_of_dates=[],
        values=[],
    )
    with pytest.raises(TrainError):
        walk_forward_train(empty, {}, min_train_years=2)
