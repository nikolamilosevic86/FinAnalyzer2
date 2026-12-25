"""Model validation & registration tests (P3.3, design §6.1, §2.3).

- Quality gate (decision 18, realistic for honest stock-return models): mean
  within-month AUC ≥ 0.53, better than a coin flip in ≥ 70% of test years, and
  the top-decile picks beat the bottom decile on average.
- Improvement gate (design §8.5): a challenger must beat the incumbent's mean
  AUC by ≥ 0.02.
- Artifacts are versioned with metadata (feature_set_version, fold
  metrics, trained-at) so every prediction is reproducible.
- Calibration curve is computed for the validation report.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app.ml.features import FEATURE_COLUMNS, FeatureMatrix
from app.ml.registry import (
    AUC_GATE,
    IMPROVEMENT_MARGIN,
    MIN_MEAN_SPREAD,
    MIN_WIN_SHARE,
    RegistrationError,
    calibration_curve,
    gate_summary,
    register_model,
    should_register,
)
from app.ml.train import FoldMetrics

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _folds(aucs: list[float], spread: float = 0.05) -> list[FoldMetrics]:
    """Fold metrics with the given AUCs (test years 2021..)."""
    return [
        FoldMetrics(
            train_year=2020 + i,
            test_year=2021 + i,
            auc=auc,
            accuracy=0.6,
            precision=0.6,
            recall=0.6,
            n_train=100 * (i + 1),
            n_test=100,
            top_bottom_spread=spread,
            months=12,
        )
        for i, auc in enumerate(aucs)
    ]


def _matrix(n: int = 50) -> FeatureMatrix:
    """A small feature matrix for calibration tests."""
    return FeatureMatrix(
        feature_set_version="features-v2",
        columns=list(FEATURE_COLUMNS),
        tickers=[f"T{i:02d}" for i in range(n)],
        as_of_dates=[date(2024, 6, 30)] * n,
        values=[[0.5] * len(FEATURE_COLUMNS) for _ in range(n)],
    )


# ---------------------------------------------------------------------------
# Registration gates
# ---------------------------------------------------------------------------


def test_registration_requires_auc_improvement_of_2pts() -> None:
    """A challenger must beat the incumbent AUC by ≥ 0.02 to register."""
    incumbent_auc = 0.54
    # +0.01 — below the margin → rejected.
    assert should_register(_folds([0.54, 0.56]), incumbent_auc=incumbent_auc) is False
    # +0.02 — exactly at the margin → accepted (≥).
    assert should_register(_folds([0.55, 0.57]), incumbent_auc=incumbent_auc) is True
    # +0.05 — clearly better → accepted.
    assert should_register(_folds([0.58, 0.60]), incumbent_auc=incumbent_auc) is True


def test_registration_requires_the_mean_auc_gate() -> None:
    """Mean AUC below 0.53 fails even when it improves on the incumbent."""
    assert should_register(_folds([0.51, 0.53]), incumbent_auc=0.40) is False


def test_first_model_needs_no_incumbent() -> None:
    """The first registration has no incumbent — only the quality gate."""
    assert should_register(_folds([0.54, 0.56]), incumbent_auc=None) is True
    assert should_register(_folds([0.51, 0.52]), incumbent_auc=None) is False


def test_gate_requires_most_years_to_beat_a_coin_flip() -> None:
    """A high mean carried by one lucky year is not consistent skill."""
    lucky = _folds([0.70, 0.49, 0.49, 0.49, 0.56])  # mean 0.546, 2/5 years > 0.5
    steady = _folds([0.54, 0.55, 0.53, 0.49, 0.56])  # mean 0.534, 4/5 years > 0.5

    assert should_register(lucky, incumbent_auc=None) is False
    assert should_register(steady, incumbent_auc=None) is True


def test_gate_requires_top_picks_to_beat_bottom_picks() -> None:
    assert should_register(_folds([0.56, 0.57], spread=-0.01), incumbent_auc=None) is False


def test_gate_summary_reports_each_criterion() -> None:
    summary = gate_summary(_folds([0.54, 0.49, 0.56, 0.55], spread=0.04))

    assert summary["mean_auc"] == pytest.approx(0.535)
    assert summary["win_share"] == pytest.approx(0.75)
    assert summary["mean_spread"] == pytest.approx(0.04)
    assert summary["passed"] is True


def test_degenerate_folds_block_registration() -> None:
    """A fold with undefined AUC (single-class test) blocks registration."""
    degenerate = FoldMetrics(
        train_year=2023,
        test_year=2024,
        auc=None,
        accuracy=0.9,
        precision=None,
        recall=None,
        n_train=100,
        n_test=50,
        degenerate=True,
    )
    assert should_register([*_folds([0.70]), degenerate], incumbent_auc=None) is False


# ---------------------------------------------------------------------------
# Artifact versioning
# ---------------------------------------------------------------------------


def test_model_artifact_versioned_with_metadata() -> None:
    """Registered artifacts carry model version + feature set + metrics."""
    folds = _folds([0.70, 0.74])
    artifact = register_model(
        model_name="random_forest",
        folds=folds,
        feature_set_version="features-v2",
        incumbent_auc=0.68,
        trained_at=date(2026, 12, 22),
    )
    assert artifact.model_name == "random_forest"
    assert artifact.model_version.startswith("random_forest-")
    assert artifact.feature_set_version == "features-v2"
    assert artifact.mean_auc == pytest.approx(0.72)
    assert artifact.fold_metrics == folds
    assert artifact.trained_at == date(2026, 12, 22)
    assert artifact.improvement == pytest.approx(0.72 - 0.68)


def test_registration_rejects_below_gate_with_error() -> None:
    """register_model raises a typed error when the gates fail."""
    with pytest.raises(RegistrationError):
        register_model(
            model_name="random_forest",
            folds=_folds([0.50, 0.52]),
            feature_set_version="features-v2",
            incumbent_auc=None,
            trained_at=date(2026, 12, 22),
        )


def test_artifact_metadata_serializable() -> None:
    """The artifact's metadata dict is JSON-ready for model_output rows."""
    artifact = register_model(
        model_name="lightgbm",
        folds=_folds([0.70, 0.74]),
        feature_set_version="features-v2",
        incumbent_auc=0.68,
        trained_at=date(2026, 12, 22),
    )
    metadata = artifact.metadata()
    assert metadata["model_name"] == "lightgbm"
    assert metadata["feature_set_version"] == "features-v2"
    assert metadata["mean_auc"] == pytest.approx(0.72)
    assert metadata["fold_count"] == 2
    assert metadata["auc_gate"] == AUC_GATE
    assert metadata["min_win_share"] == MIN_WIN_SHARE
    assert metadata["improvement_margin"] == IMPROVEMENT_MARGIN


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------


def test_calibration_curve_computed() -> None:
    """The calibration curve bins predicted probabilities vs outcomes."""
    # 10 predictions: the top half are all positives, bottom half negatives.
    probabilities = [0.1, 0.2, 0.3, 0.4, 0.45, 0.55, 0.6, 0.7, 0.8, 0.9]
    outcomes = [0, 0, 0, 0, 0, 1, 1, 1, 1, 1]
    curve = calibration_curve(probabilities, outcomes, n_bins=5)
    assert len(curve) == 5
    # Lowest bin [0, 0.2): only 0.1 → mean 0.1, observed positive rate 0.
    assert curve[0].mean_predicted == pytest.approx(0.1)
    assert curve[0].fraction_positive == pytest.approx(0.0)
    # Highest bin [0.8, 1.0]: 0.8 and 0.9 → mean 0.85, positive rate 1.
    assert curve[-1].mean_predicted == pytest.approx(0.85)
    assert curve[-1].fraction_positive == pytest.approx(1.0)


def test_calibration_empty_input_returns_empty() -> None:
    """No predictions → an empty curve, not an error."""
    assert calibration_curve([], [], n_bins=5) == []


def test_calibration_length_mismatch_raises() -> None:
    """Mismatched probability/outcome lengths are a caller bug."""
    from app.ml.registry import CalibrationError

    with pytest.raises(CalibrationError):
        calibration_curve([0.5, 0.6], [1], n_bins=2)


# ---------------------------------------------------------------------------
# Decile spread (validation report input, design §8.5)
# ---------------------------------------------------------------------------


def test_decile_spread_of_predicted_probability() -> None:
    """Top-decile minus bottom-decile observed rate is computed."""
    # 10 rows: probability and outcome perfectly aligned.
    probabilities = [0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95]
    outcomes = [0, 0, 0, 0, 0, 1, 1, 1, 1, 1]
    from app.ml.registry import decile_spread

    spread = decile_spread(probabilities, outcomes, n_deciles=2)
    assert spread == pytest.approx(1.0 - 0.0)


def test_decile_spread_needs_data() -> None:
    """Empty inputs → None (nothing to measure), not an error."""
    from app.ml.registry import decile_spread

    assert decile_spread([], [], n_deciles=2) is None


# ---------------------------------------------------------------------------
# Sanity on constants
# ---------------------------------------------------------------------------


def test_gate_constants_match_decision_18() -> None:
    """Realistic gate (decision 18) and the §8.5 improvement margin."""
    assert AUC_GATE == 0.53
    assert MIN_WIN_SHARE == 0.7
    assert MIN_MEAN_SPREAD == 0.0
    assert IMPROVEMENT_MARGIN == 0.02


def test_artifact_is_frozen() -> None:
    """Artifacts are immutable — a registered model cannot be mutated."""
    artifact = register_model(
        model_name="random_forest",
        folds=_folds([0.70, 0.74]),
        feature_set_version="features-v2",
        incumbent_auc=None,
        trained_at=date(2026, 12, 22),
    )
    with pytest.raises(Exception):  # noqa: B017, PT011 - FrozenInstanceError
        artifact.mean_auc = Decimal("0.99")  # type: ignore[misc]
