"""Model drift monitoring (P3.7, design §8.2).

Post-scoring-run drift checks:

- **Feature PSI** (Population Stability Index) per feature vs. the
  training snapshot — quantile-binned against the training distribution.
- **Prediction-distribution shift**: mean move + PSI of the predicted
  probabilities vs. the training-time prediction distribution.
- **Alert** on PSI > 0.2 (the industry-standard drift threshold):
  a structured log line per alert plus a health flag surfaced through
  ``/admin/health``.

PSI convention: quantile bins from the *training* distribution; empty
current bins are floored at a small epsilon (1e-6) so a vanished bin
produces a large positive contribution instead of a division error.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.core.logging import get_logger

logger = get_logger(__name__)

# Alert threshold (design §8.2): PSI > 0.2 means material drift.
PSI_ALERT_THRESHOLD = 0.2

# Epsilon floor for empty bins (standard PSI convention).
_PSI_EPSILON = 1e-6

# Default bin count for the PSI quantile bins.
_DEFAULT_BINS = 10


class DriftError(ValueError):
    """The drift check inputs are malformed."""


@dataclass(frozen=True)
class DriftAlert:
    """One drift alert (feature or prediction distribution)."""

    kind: str  # "feature" | "prediction"
    feature: str | None
    psi: float
    threshold: float

    def __str__(self) -> str:
        """A structured-log-friendly rendering."""
        name = self.feature if self.feature else "predictions"
        return f"{self.kind}_drift {name}: PSI={self.psi:.4f} > {self.threshold}"


@dataclass(frozen=True)
class PredictionShift:
    """Prediction-distribution shift vs. the training-time distribution."""

    mean_training: float
    mean_current: float
    psi: float | None


@dataclass(frozen=True)
class DriftReport:
    """The outcome of one drift-check run."""

    alerts: list[DriftAlert] = field(default_factory=list)
    feature_psis: dict[str, float] = field(default_factory=dict)
    prediction_shift: PredictionShift | None = None

    @property
    def has_alert(self) -> bool:
        """Whether any alert fired."""
        return bool(self.alerts)

    @property
    def health_status(self) -> str:
        """The health flag for ``/admin/health`` consumers."""
        return "drifted" if self.alerts else "ok"


def _quantile_edges(values: list[float], n_bins: int) -> list[float]:
    """Interior quantile edges of the training distribution."""
    ordered = sorted(values)
    edges: list[float] = []
    for i in range(1, n_bins):
        position = i / n_bins * (len(ordered) - 1)
        low = int(position)
        high = min(low + 1, len(ordered) - 1)
        fraction = position - low
        edges.append(ordered[low] * (1 - fraction) + ordered[high] * fraction)
    return edges


def _bin_shares(values: list[float], edges: list[float]) -> list[float]:
    """Share of values per bin defined by the interior edges."""
    n_bins = len(edges) + 1
    counts = [0] * n_bins
    for value in values:
        bin_index = sum(1 for edge in edges if value > edge)
        counts[bin_index] += 1
    total = len(values)
    return [count / total for count in counts] if total else [0.0] * n_bins


def feature_psi(
    training: list[float],
    current: list[float],
    *,
    n_bins: int | None = None,
) -> float | None:
    """Population Stability Index of a feature vs. its training distribution.

    Args:
        training: The training-time feature values (the reference bins).
        current: The current feature values.
        n_bins: Quantile bin count; None adapts to the sample size
            (``min(10, max(2, n // 5))``) so small samples don't produce
            empty bins whose epsilon floor inflates the PSI.

    Returns:
        The PSI (≥ 0), or None when either series is empty (nothing to
        compare — reported as None, never 0).
    """
    if not training or not current:
        return None
    effective_bins = (
        n_bins if n_bins is not None else min(_DEFAULT_BINS, max(2, len(training) // 5))
    )
    edges = _quantile_edges(training, effective_bins)
    training_shares = _bin_shares(training, edges)
    current_shares = _bin_shares(current, edges)
    psi = 0.0
    for train_share, current_share in zip(training_shares, current_shares, strict=True):
        train_floored = max(train_share, _PSI_EPSILON)
        current_floored = max(current_share, _PSI_EPSILON)
        psi += (current_floored - train_floored) * math.log(current_floored / train_floored)
    return psi


def prediction_shift(
    training_predictions: list[float],
    current_predictions: list[float],
) -> PredictionShift | None:
    """Prediction-distribution shift vs. the training-time predictions.

    Args:
        training_predictions: Predicted probabilities at training time.
        current_predictions: The current run's predicted probabilities.

    Returns:
        A :class:`PredictionShift` (means + PSI), or None when either
        series is empty.
    """
    if not training_predictions or not current_predictions:
        return None
    return PredictionShift(
        mean_training=sum(training_predictions) / len(training_predictions),
        mean_current=sum(current_predictions) / len(current_predictions),
        psi=feature_psi(training_predictions, current_predictions),
    )


def run_drift_checks(
    *,
    training_features: dict[str, list[float]],
    current_features: dict[str, list[float]],
    training_predictions: list[float],
    current_predictions: list[float],
) -> DriftReport:
    """Run the post-scoring-run drift checks (design §8.2).

    Args:
        training_features: Feature → training-time values.
        current_features: Feature → current-run values (must cover the
            same feature keys).
        training_predictions: Training-time predicted probabilities.
        current_predictions: Current predicted probabilities.

    Returns:
        A :class:`DriftReport`; every PSI above the threshold emits an
        alert **and** a structured log line (the design's alert path).

    Raises:
        DriftError: When the current features are missing a training
            feature (a silent skip would hide exactly the drift we are
            looking for).
    """
    missing = set(training_features) - set(current_features)
    if missing:
        raise DriftError(f"current features missing training features: {sorted(missing)}")

    alerts: list[DriftAlert] = []
    psis: dict[str, float] = {}
    for feature, training_values in training_features.items():
        psi = feature_psi(training_values, current_features.get(feature, []))
        if psi is None:
            continue
        psis[feature] = psi
        if psi > PSI_ALERT_THRESHOLD:
            alert = DriftAlert(
                kind="feature", feature=feature, psi=psi, threshold=PSI_ALERT_THRESHOLD
            )
            alerts.append(alert)
            logger.warning("model_drift_alert", alert=str(alert), kind="feature")

    shift = prediction_shift(training_predictions, current_predictions)
    if shift is not None and shift.psi is not None and shift.psi > PSI_ALERT_THRESHOLD:
        alert = DriftAlert(
            kind="prediction", feature=None, psi=shift.psi, threshold=PSI_ALERT_THRESHOLD
        )
        alerts.append(alert)
        logger.warning("model_drift_alert", alert=str(alert), kind="prediction")

    return DriftReport(
        alerts=alerts,
        feature_psis=psis,
        prediction_shift=shift,
    )
