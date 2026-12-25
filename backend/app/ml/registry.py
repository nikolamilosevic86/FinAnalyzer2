"""Model validation & registration (P3.3, design §6.1, §2.3, §8.5).

A model is registered only when it passes **both** gates:

- **Quality gate (decision 18).** All three must hold over the walk-forward test years:
  mean within-month AUC ≥ 0.53; AUC above 0.5 in ≥ 70% of years; and a positive mean
  top-minus-bottom decile return spread. The original 0.65 target (§2.3) came from
  the paper's random-split results. On clean point-in-time data, honest
  one-year stock-ranking models reach about 0.52–0.57, so 0.65 could only be passed
  by a leaking model.
- **Improvement gate (§8.5):** mean AUC ≥ incumbent + 0.02 (2 points).

Registered artifacts are frozen and carry full metadata (model version,
feature-set version, per-fold metrics, trained-at date) so every
prediction is reproducible. The validation report inputs — calibration
curve and decile spread of the predicted probability — are computed here.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.ml.train import FoldMetrics

# Quality gate (decision 18): mean within-month AUC, share of test years better than
# a coin flip, and the mean top-minus-bottom decile 12-month return spread.
AUC_GATE = 0.53
MIN_WIN_SHARE = 0.7
MIN_MEAN_SPREAD = 0.0
_COIN_FLIP_AUC = 0.5
# Improvement margin over the incumbent (design §8.5: ≥ 2 points).
IMPROVEMENT_MARGIN = 0.02
# Epsilon for float-safe "exactly at the margin" comparisons.
_EPSILON = 1e-9


class RegistrationError(ValueError):
    """The model failed the registration gates and must not ship."""


class CalibrationError(ValueError):
    """Calibration inputs are malformed (length mismatch)."""


@dataclass(frozen=True)
class CalibrationBin:
    """One calibration-curve bin."""

    mean_predicted: float
    fraction_positive: float
    count: int


@dataclass(frozen=True)
class ModelArtifact:
    """A registered model artifact with full provenance metadata.

    Attributes:
        model_name: e.g. ``random_forest`` or ``lightgbm``.
        model_version: Unique version tag (name + short hash).
        feature_set_version: The feature definition this model was
            trained on (predictions are only valid for the same version).
        mean_auc: Mean out-of-sample AUC across folds.
        fold_metrics: Per-fold metrics (AUC primary).
        trained_at: The training date.
        improvement: AUC improvement over the incumbent (None = first).
    """

    model_name: str
    model_version: str
    feature_set_version: str
    mean_auc: float
    fold_metrics: list[FoldMetrics] = field(default_factory=list)
    trained_at: date | None = None
    improvement: float | None = None

    def metadata(self) -> dict[str, Any]:
        """JSON-ready metadata for ``model_output`` rows and reports."""
        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "feature_set_version": self.feature_set_version,
            "mean_auc": self.mean_auc,
            "fold_count": len(self.fold_metrics),
            "fold_aucs": [fold.auc for fold in self.fold_metrics],
            "trained_at": self.trained_at.isoformat() if self.trained_at else None,
            "improvement": self.improvement,
            "auc_gate": AUC_GATE,
            "min_win_share": MIN_WIN_SHARE,
            "min_mean_spread": MIN_MEAN_SPREAD,
            "improvement_margin": IMPROVEMENT_MARGIN,
        }


def gate_summary(folds: list[FoldMetrics]) -> dict[str, Any]:
    """Evaluate the three quality-gate criteria over the walk-forward folds.

    Args:
        folds: Per-test-year out-of-sample metrics.

    Returns:
        ``mean_auc``, ``win_share`` (share of years with AUC > 0.5) and
        ``mean_spread`` (mean top-minus-bottom decile return, decimal fraction).
        Each is None when undefined. ``passed`` is True only when every fold has an
        AUC and all three criteria hold.
    """
    aucs = [float(f.auc) for f in folds if f.auc is not None]
    spreads = [float(f.top_bottom_spread) for f in folds if f.top_bottom_spread is not None]
    mean_auc = sum(aucs) / len(aucs) if aucs else None
    win_share = sum(a > _COIN_FLIP_AUC for a in aucs) / len(aucs) if aucs else None
    mean_spread = sum(spreads) / len(spreads) if spreads else None
    passed = (
        bool(folds)
        and len(aucs) == len(folds)
        and mean_auc is not None
        and mean_auc >= AUC_GATE - _EPSILON
        and win_share is not None
        and win_share >= MIN_WIN_SHARE - _EPSILON
        and mean_spread is not None
        and mean_spread > MIN_MEAN_SPREAD
    )
    return {
        "mean_auc": mean_auc,
        "win_share": win_share,
        "mean_spread": mean_spread,
        "passed": passed,
    }


def should_register(
    folds: list[FoldMetrics],
    *,
    incumbent_auc: float | None,
) -> bool:
    """Whether the fold metrics pass the quality gate and the improvement gate.

    Args:
        folds: The challenger's per-fold out-of-sample metrics.
        incumbent_auc: The incumbent's mean AUC (None = first model).

    Returns:
        True when :func:`gate_summary` passes and, if an incumbent exists, the mean
        AUC beats it by the improvement margin.
    """
    summary = gate_summary(folds)
    if not summary["passed"]:
        return False
    if incumbent_auc is None:
        return True
    return float(summary["mean_auc"]) >= incumbent_auc + IMPROVEMENT_MARGIN - _EPSILON


def register_model(
    *,
    model_name: str,
    folds: list[FoldMetrics],
    feature_set_version: str,
    incumbent_auc: float | None,
    trained_at: date,
) -> ModelArtifact:
    """Register a model artifact after the gates pass.

    Args:
        model_name: The model family name.
        folds: Per-fold out-of-sample metrics.
        feature_set_version: The feature-set version used in training.
        incumbent_auc: The incumbent's mean AUC (None = first model).
        trained_at: The training date.

    Returns:
        A frozen :class:`ModelArtifact`.

    Raises:
        RegistrationError: When the gates fail — the failure is the
            documented outcome (design §2.3: iterate features, don't ship).
    """
    if not should_register(folds, incumbent_auc=incumbent_auc):
        aucs = [fold.auc for fold in folds]
        raise RegistrationError(
            f"model {model_name!r} failed registration gates: "
            f"fold AUCs={aucs}, gate={AUC_GATE}, "
            f"incumbent={incumbent_auc}, margin={IMPROVEMENT_MARGIN}"
        )
    defined_aucs = [float(fold.auc) for fold in folds if fold.auc is not None]
    mean_auc = sum(defined_aucs) / len(defined_aucs)
    return ModelArtifact(
        model_name=model_name,
        model_version=f"{model_name}-{uuid.uuid4().hex[:8]}",
        feature_set_version=feature_set_version,
        mean_auc=mean_auc,
        fold_metrics=list(folds),
        trained_at=trained_at,
        improvement=None if incumbent_auc is None else mean_auc - incumbent_auc,
    )


def calibration_curve(
    probabilities: list[float],
    outcomes: list[int],
    *,
    n_bins: int,
) -> list[CalibrationBin]:
    """Bin predicted probabilities vs observed positive rates.

    Args:
        probabilities: Predicted probabilities in [0, 1].
        outcomes: Observed 0/1 outcomes (aligned with probabilities).
        n_bins: Equal-width bins across [0, 1].

    Returns:
        One :class:`CalibrationBin` per non-empty bin, ascending.

    Raises:
        CalibrationError: When the input lengths differ.
    """
    if len(probabilities) != len(outcomes):
        raise CalibrationError(
            f"probabilities ({len(probabilities)}) and outcomes "
            f"({len(outcomes)}) must have the same length"
        )
    if not probabilities:
        return []
    bins: list[CalibrationBin] = []
    for bin_index in range(n_bins):
        low = bin_index / n_bins
        high = (bin_index + 1) / n_bins
        members = [
            (p, y)
            for p, y in zip(probabilities, outcomes, strict=True)
            if (low <= p < high) or (bin_index == n_bins - 1 and p == 1.0)
        ]
        if not members:
            continue
        bins.append(
            CalibrationBin(
                mean_predicted=sum(p for p, _ in members) / len(members),
                fraction_positive=sum(y for _, y in members) / len(members),
                count=len(members),
            )
        )
    return bins


def decile_spread(
    probabilities: list[float],
    outcomes: list[int],
    *,
    n_deciles: int,
) -> float | None:
    """Top-decile minus bottom-decile observed positive rate.

    Args:
        probabilities: Predicted probabilities.
        outcomes: Observed 0/1 outcomes (aligned).
        n_deciles: Number of equal-count buckets (2 = median split).

    Returns:
        The spread as a fraction (e.g. 0.35 = top bucket outperforms the
        bottom by 35 percentage points), or None when there is no data.
    """
    if not probabilities or len(probabilities) != len(outcomes):
        return None
    paired = sorted(
        zip(probabilities, outcomes, strict=True),
        key=lambda pair: pair[0],
    )
    bucket_size = max(1, len(paired) // n_deciles)
    bottom = paired[:bucket_size]
    top = paired[-bucket_size:]
    bottom_rate = sum(y for _, y in bottom) / len(bottom)
    top_rate = sum(y for _, y in top) / len(top)
    return top_rate - bottom_rate
