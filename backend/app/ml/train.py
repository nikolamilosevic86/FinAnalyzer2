"""Walk-forward training pipeline (P3.2, design §6.1).

Label: ``y = 1`` iff ``adj_close(t+1y) / adj_close(t) − 1 ≥ 10%`` on the
adjusted close (splits/dividends handled upstream by the price sync).

Training protocol (design §6.1 — **no random k-fold anywhere**):

- Walk-forward expanding-window CV: train on years ≤ T, test on T+1,
  repeated across the history. The first ``min_train_years`` years seed
  the first fold.
- Class imbalance handled with class weights (no resampling — the test
  distribution must stay honest).
- Random Forest is the reference model (paper's method); LightGBM the
  challenger (registered in P3.3/P3.5).

Per-fold metrics: AUC (primary gate), accuracy, precision, recall.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, precision_score, recall_score, roc_auc_score

from app.ml.features import FeatureMatrix

# Label threshold (design §6.1): ≥ 10% total return over one year.
_LABEL_THRESHOLD = 0.10
# Forward horizon in calendar days (the design's 1-year label).
_FORWARD_DAYS = 365
# Tolerance when matching the forward date to an available bar (markets
# are closed ~weekends/holidays; the first bar on/after t+1y is used).
_FORWARD_TOLERANCE_DAYS = 14


class TrainError(ValueError):
    """The training pipeline cannot run with the given inputs."""


@dataclass(frozen=True)
class FoldMetrics:
    """Metrics for one walk-forward fold.

    Attributes:
        train_year: The last year included in training (T).
        test_year: The held-out year (T+1).
        auc: ROC AUC (primary gate); None when the test fold has one class.
        accuracy: Directional accuracy on the test fold.
        precision: Precision of the positive class.
        recall: Recall of the positive class.
        n_train: Training rows.
        n_test: Test rows.
        degenerate: True when metrics are undefined (single-class test).
    """

    train_year: int
    test_year: int
    auc: float | None
    accuracy: float | None
    precision: float | None
    recall: float | None
    n_train: int
    n_test: int
    degenerate: bool = False


@dataclass(frozen=True)
class FoldResult:
    """One walk-forward fold: its date split and metrics."""

    train_dates: list[date]
    test_dates: list[date]
    metrics: FoldMetrics
    # Ticker → predicted probability on the test fold (provenance for
    # the backtest harness and the inference comparison).
    predictions: dict[str, float] = field(default_factory=dict)


def build_labels(
    prices: dict[str, dict[date, Decimal]],
    *,
    feature_dates: list[date],
) -> dict[tuple[str, date], int | None]:
    """Build 1-year forward-return labels on the adjusted close.

    Args:
        prices: Ticker → (date → adjusted close) map.
        feature_dates: The feature dates to label.

    Returns:
        (ticker, feature_date) → 1/0, or None when no adjusted close
        exists at/after the forward date (the row is excluded from
        training rather than labeled with a partial window).
    """
    labels: dict[tuple[str, date], int | None] = {}
    for ticker, series in prices.items():
        for day in feature_dates:
            base = series.get(day)
            if base is None or base <= 0:
                labels[(ticker, day)] = None
                continue
            forward_day = day + timedelta(days=_FORWARD_DAYS)
            # First available bar on/after the forward date (within the
            # tolerance — beyond that the window is effectively shorter
            # and the label would be biased).
            forward = next(
                (
                    value
                    for d, value in sorted(series.items())
                    if forward_day <= d <= forward_day + timedelta(days=_FORWARD_TOLERANCE_DAYS)
                ),
                None,
            )
            if forward is None or forward <= 0:
                labels[(ticker, day)] = None
                continue
            total_return = float(forward) / float(base) - 1
            labels[(ticker, day)] = int(total_return >= _LABEL_THRESHOLD)
    return labels


def _yearly_split(
    matrix: FeatureMatrix,
    labels: dict[tuple[str, date], int | None],
) -> dict[int, list[int]]:
    """Year → row indices with a defined label."""
    by_year: dict[int, list[int]] = {}
    for index, day in enumerate(matrix.as_of_dates):
        if labels.get((matrix.tickers[index], day)) is None:
            continue
        by_year.setdefault(day.year, []).append(index)
    return by_year


def walk_forward_train(
    matrix: FeatureMatrix,
    labels: dict[tuple[str, date], int | None],
    *,
    min_train_years: int = 3,
) -> list[FoldResult]:
    """Run walk-forward expanding-window CV (design §6.1).

    Args:
        matrix: The versioned feature matrix (rows aligned with labels).
        labels: (ticker, feature_date) → 1/0/None from :func:`build_labels`.
        min_train_years: Years in the first fold's training window.

    Returns:
        One :class:`FoldResult` per test year, in chronological order.

    Raises:
        TrainError: When the matrix is empty or history is shorter than
            ``min_train_years + 1`` years (no test fold would exist).
    """
    if not matrix.values:
        raise TrainError("cannot train on an empty feature matrix")

    by_year = _yearly_split(matrix, labels)
    years = sorted(by_year)
    if len(years) < min_train_years + 1:
        raise TrainError(f"need ≥ {min_train_years + 1} years of labeled history, got {len(years)}")

    folds: list[FoldResult] = []
    for test_year in years[min_train_years:]:
        train_indices = [index for year in years if year < test_year for index in by_year[year]]
        test_indices = list(by_year[test_year])

        y_train = np.array(
            [labels[(matrix.tickers[i], matrix.as_of_dates[i])] for i in train_indices],
            dtype=np.int64,
        )
        y_test = np.array(
            [labels[(matrix.tickers[i], matrix.as_of_dates[i])] for i in test_indices],
            dtype=np.int64,
        )
        x_train = np.array(
            [[np.nan if v is None else v for v in matrix.values[i]] for i in train_indices],
            dtype=np.float64,
        )
        x_test = np.array(
            [[np.nan if v is None else v for v in matrix.values[i]] for i in test_indices],
            dtype=np.float64,
        )
        # Tree models need a finite value; NaN → a neutral sentinel column
        # value plus a missing-indicator would be the upgrade path. For v1
        # the sentinel keeps the pipeline honest: the model can split on it.
        x_train = np.nan_to_num(x_train, nan=0.0)
        x_test = np.nan_to_num(x_test, nan=0.0)

        model = RandomForestClassifier(
            n_estimators=200,
            min_samples_leaf=5,
            class_weight="balanced",  # imbalance via weights, not resampling
            random_state=42,
            n_jobs=-1,
        )
        model.fit(x_train, y_train)
        # A single-class training set yields predict_proba with one column;
        # the positive-class probability is then column 0 (or all-0.5).
        proba = model.predict_proba(x_test)
        probabilities = proba[:, 1] if proba.shape[1] > 1 else proba[:, 0]

        degenerate = len(set(y_test.tolist())) < 2
        metrics = FoldMetrics(
            train_year=test_year - 1,
            test_year=test_year,
            auc=None if degenerate else float(roc_auc_score(y_test, probabilities)),
            accuracy=float(accuracy_score(y_test, probabilities >= 0.5)),
            precision=(
                None
                if degenerate
                else float(precision_score(y_test, probabilities >= 0.5, zero_division=0))
            ),
            recall=float(recall_score(y_test, probabilities >= 0.5, zero_division=0)),
            n_train=len(train_indices),
            n_test=len(test_indices),
            degenerate=degenerate,
        )
        folds.append(
            FoldResult(
                train_dates=[matrix.as_of_dates[i] for i in train_indices],
                test_dates=[matrix.as_of_dates[i] for i in test_indices],
                metrics=metrics,
                predictions={
                    matrix.tickers[i]: float(probabilities[position])
                    for position, i in enumerate(test_indices)
                },
            )
        )
    return folds
