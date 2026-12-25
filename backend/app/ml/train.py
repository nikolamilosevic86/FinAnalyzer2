"""Walk-forward training and validation (features-v2, design §6.1).

Label: ``y = 1`` iff the total return over the next 12 months is ≥ 10% (the
paper's label; dividends included through the adjusted close).

Protocol (no random k-fold anywhere — random splits leak the future):

- One fold per test year ``T`` with an expanding training window.
- **12-month embargo:** a training row dated ``t`` has a label covering
  ``t → t + 12 months``. Only rows whose label window ends before ``T`` starts are
  used for training, so the newest training rows are dated December of ``T − 2``.
- **Within-month AUC:** ROC AUC is computed separately for every test month (stocks
  ranked against each other on the same date) and averaged. A pooled AUC would
  partly reward guessing which months were good for the whole market, which a stock
  ranking cannot use.
- **Top-minus-bottom decile spread:** the mean 12-month return of the model's top 10%
  minus its bottom 10% each month, averaged. This measures economic usefulness.
- Random Forest (the paper's method) with leaves of at least :data:`MAX_LEAF_SIZE`
  rows (fewer only for tiny training sets) and a third of the features per split.
  Stock returns are mostly noise, so leaves of a few rows (the v1 default, 5) fit
  noise. On the live point-in-time panel, leaves of 20–50 rows validated best, and
  larger leaves (250–3,000) lost AUC. Class imbalance is handled with class weights;
  missing values stay NaN.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, precision_score, recall_score, roc_auc_score

# Label threshold: ≥ 10% total return over one year.
LABEL_THRESHOLD = 0.10
# Random Forest settings (see the module docstring and docs/ml-pipeline.md).
MAX_LEAF_SIZE = 50
_MIN_LEAF_SIZE = 5
_LEAF_FRACTION_DIVISOR = 10
_MAX_FEATURES = 0.33
_RANDOM_STATE = 42
# Extreme buckets for the return spread (10% = deciles).
_DECILE = 0.1
# Fewer test rows than this in a month → that month is skipped for the spread.
_MIN_ROWS_FOR_SPREAD = 10
_MONTHS_PER_YEAR = 12


class TrainError(ValueError):
    """The training pipeline cannot run with the given inputs."""


@dataclass(frozen=True)
class FoldMetrics:
    """Out-of-sample metrics for one test year.

    Attributes:
        train_year: Year of the newest training row (``test_year`` − 2, the embargo).
        test_year: The held-out year.
        auc: Mean within-month ROC AUC (0.5 = coin flip); None if undefined.
        accuracy: Share of correct predictions at a 0.5 threshold.
        precision: Precision of the positive class.
        recall: Recall of the positive class.
        n_train: Training rows.
        n_test: Test rows.
        top_bottom_spread: Mean monthly 12-month return of the top-decile picks minus
            the bottom decile (decimal fraction); None if too few rows.
        months: Test months with a defined within-month AUC.
        degenerate: True when the test year has a single class.
    """

    train_year: int
    test_year: int
    auc: float | None
    accuracy: float | None
    precision: float | None
    recall: float | None
    n_train: int
    n_test: int
    top_bottom_spread: float | None = None
    months: int = 0
    degenerate: bool = False


@dataclass(frozen=True)
class FoldResult:
    """One walk-forward fold: its date split, metrics and test predictions."""

    train_end: date
    test_dates: list[date]
    metrics: FoldMetrics
    probabilities: list[float] = field(default_factory=list)


def is_positive(forward_returns: np.ndarray) -> np.ndarray:
    """1 where the 12-month total return is ≥ 10%, else 0."""
    return (forward_returns >= LABEL_THRESHOLD - 1e-12).astype(np.int64)


def leaf_size(n_rows: int) -> int:
    """Minimum rows per tree leaf: 50, or 10% of the rows for tiny sets (at least 5)."""
    return int(min(MAX_LEAF_SIZE, max(_MIN_LEAF_SIZE, n_rows // _LEAF_FRACTION_DIVISOR)))


def make_model(n_rows: int, *, n_estimators: int) -> RandomForestClassifier:
    """The Random Forest used for validation folds and the final model.

    Args:
        n_rows: Training rows (sets the leaf size).
        n_estimators: Number of trees.
    """
    return RandomForestClassifier(
        n_estimators=n_estimators,
        min_samples_leaf=leaf_size(n_rows),
        max_features=_MAX_FEATURES,
        class_weight="balanced",
        random_state=_RANDOM_STATE,
        n_jobs=-1,
    )


def _month_groups(dates: list[date]) -> dict[tuple[int, int], list[int]]:
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, day in enumerate(dates):
        groups[(day.year, day.month)].append(index)
    return groups


def _month_aucs(y: np.ndarray, scores: np.ndarray, dates: list[date]) -> list[float]:
    aucs: list[float] = []
    for indices in _month_groups(dates).values():
        labels = y[indices]
        if 0 < int(labels.sum()) < len(labels):
            aucs.append(float(roc_auc_score(labels, scores[indices])))
    return aucs


def within_month_auc(y: np.ndarray, scores: np.ndarray, dates: list[date]) -> float | None:
    """Mean ROC AUC over months that have both classes; None if no month qualifies."""
    aucs = _month_aucs(y, scores, dates)
    return float(np.mean(aucs)) if aucs else None


def top_bottom_spread(
    forward_returns: np.ndarray, scores: np.ndarray, dates: list[date]
) -> float | None:
    """Mean over months of (top-decile − bottom-decile) mean 12-month return.

    Returns:
        A decimal fraction (0.05 = the top picks returned 5 points more), or None
        when no month has at least 10 rows.
    """
    spreads: list[float] = []
    for indices in _month_groups(dates).values():
        if len(indices) < _MIN_ROWS_FOR_SPREAD:
            continue
        order = np.argsort(scores[indices], kind="stable")
        bucket = max(1, int(len(indices) * _DECILE))
        month_returns = forward_returns[indices][order]
        spreads.append(float(month_returns[-bucket:].mean() - month_returns[:bucket].mean()))
    return float(np.mean(spreads)) if spreads else None


def _embargo_end(test_year: int) -> int:
    """Month index (year·12 + month − 1) of the last training month for ``test_year``."""
    return (test_year - 1) * _MONTHS_PER_YEAR - 1


def walk_forward(
    x: np.ndarray,
    forward_returns: np.ndarray,
    dates: list[date],
    *,
    n_estimators: int,
    min_train_years: int = 3,
) -> list[FoldResult]:
    """Expanding-window, year-by-year validation with a 12-month embargo.

    Args:
        x: Feature matrix (rows × features, NaN = missing).
        forward_returns: Realised 12-month total return per row (decimal fraction).
        dates: Row dates (month-ends).
        n_estimators: Trees per fold model.
        min_train_years: Distinct training years the first fold needs.

    Returns:
        One :class:`FoldResult` per test year, oldest first.

    Raises:
        TrainError: Misaligned inputs, or too little history for a single fold.
    """
    if not (len(x) == len(forward_returns) == len(dates)) or len(dates) == 0:
        raise TrainError("features, returns and dates must be non-empty and aligned")
    y = is_positive(forward_returns)
    month_index = np.array([d.year * _MONTHS_PER_YEAR + d.month - 1 for d in dates])
    years = np.array([d.year for d in dates])
    first_year = int(years.min())
    folds: list[FoldResult] = []
    for test_year in sorted(set(years.tolist())):
        train_mask = month_index <= _embargo_end(test_year)
        if len(set(years[train_mask].tolist())) < min_train_years:
            continue
        test_mask = years == test_year
        y_train = y[train_mask]
        if len(set(y_train.tolist())) < 2:  # noqa: PLR2004 - two classes
            continue
        model = make_model(int(train_mask.sum()), n_estimators=n_estimators)
        model.fit(x[train_mask], y_train)
        probabilities = model.predict_proba(x[test_mask])[:, 1]
        y_test = y[test_mask]
        test_dates = [d for d, keep in zip(dates, test_mask, strict=True) if keep]
        predicted = probabilities >= 0.5  # noqa: PLR2004 - decision threshold
        degenerate = len(set(y_test.tolist())) < 2  # noqa: PLR2004 - two classes
        folds.append(
            FoldResult(
                train_end=max(d for d, keep in zip(dates, train_mask, strict=True) if keep),
                test_dates=test_dates,
                probabilities=probabilities.tolist(),
                metrics=FoldMetrics(
                    train_year=test_year - 2,
                    test_year=test_year,
                    auc=within_month_auc(y_test, probabilities, test_dates),
                    accuracy=float(accuracy_score(y_test, predicted)),
                    precision=(
                        None
                        if degenerate
                        else float(precision_score(y_test, predicted, zero_division=0))
                    ),
                    recall=float(recall_score(y_test, predicted, zero_division=0)),
                    n_train=int(train_mask.sum()),
                    n_test=int(test_mask.sum()),
                    top_bottom_spread=top_bottom_spread(
                        forward_returns[test_mask], probabilities, test_dates
                    ),
                    months=len(_month_aucs(y_test, probabilities, test_dates)),
                    degenerate=degenerate,
                ),
            )
        )
    if not folds:
        raise TrainError(
            f"need ≥ {min_train_years} training years before a test year "
            f"(history starts {first_year})"
        )
    return folds
