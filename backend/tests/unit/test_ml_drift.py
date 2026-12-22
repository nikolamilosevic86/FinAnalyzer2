"""Model drift monitoring tests (P3.7, design §8.2).

Post-scoring-run drift checks:

- **Feature-distribution PSI** (Population Stability Index) of each
  feature vs. the training snapshot.
- **Prediction-distribution shift** recorded per run.
- **Alert** (structured log + health flag) when PSI > 0.2 — the
  industry-standard drift threshold.

A synthetic drift fixture triggers the alert; a stable fixture does not.
"""

from __future__ import annotations

import pytest
from app.ml.drift import (
    PSI_ALERT_THRESHOLD,
    DriftAlert,
    DriftError,
    feature_psi,
    prediction_shift,
    run_drift_checks,
)

# ---------------------------------------------------------------------------
# PSI computation
# ---------------------------------------------------------------------------


def test_psi_computed_against_training_distribution() -> None:
    """PSI compares current feature bins against the training snapshot.

    Identical distributions → PSI 0. A shifted distribution → PSI > 0.
    """
    training = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    identical = list(training)
    assert feature_psi(training, identical) == pytest.approx(0.0)

    # Current data shifted far upward → large PSI.
    shifted = [v + 5.0 for v in training]
    assert feature_psi(training, shifted) > 1.0


def test_psi_known_reference_value() -> None:
    """PSI matches a hand-computed two-bin reference.

    Training: half below 0.5, half above. Current: all above 0.5.
    Training bins (quantiles of training): [0.5, 0.5]. Current shares:
    [0.0, 1.0]. PSI = Σ (cur − train) · ln(cur/train)
                = (0−0.5)·ln(0) + (1−0.5)·ln(2) → with the standard
    epsilon floor for empty bins: (0.5)·ln(0.5/ε-term) dominates.
    We pin the exact value via the epsilon convention below.
    """
    training = [0.1, 0.2, 0.3, 0.4, 0.6, 0.7, 0.8, 0.9]
    current = [0.6, 0.7, 0.8, 0.9]
    psi = feature_psi(training, current, n_bins=2)
    # Bin 1 (upper half): train share 0.5, current share 1.0.
    # Bin 0 (lower half): train share 0.5, current share 0.0 → floored.
    # With epsilon 1e-6: (1e-6 − 0.5)·ln(1e-6/0.5) + (1 − 0.5)·ln(2)
    import math

    epsilon = 1e-6
    expected = (epsilon - 0.5) * math.log(epsilon / 0.5) + 0.5 * math.log(1.0 / 0.5)
    assert psi == pytest.approx(expected, rel=1e-6)


def test_psi_alert_threshold_is_0_2() -> None:
    """The alert threshold matches the design (PSI > 0.2)."""
    assert PSI_ALERT_THRESHOLD == 0.2


def test_psi_symmetric_enough_for_stable_data() -> None:
    """Resampled-but-identical distributions give a near-zero PSI."""
    training = [float(i) for i in range(100)]
    current = [float(i) + 0.01 for i in range(100)]
    assert feature_psi(training, current) < 0.05


def test_psi_needs_data() -> None:
    """Empty inputs → None (nothing to compare), not an error."""
    assert feature_psi([], [1.0, 2.0]) is None
    assert feature_psi([1.0, 2.0], []) is None


# ---------------------------------------------------------------------------
# Prediction-distribution shift
# ---------------------------------------------------------------------------


def test_prediction_distribution_shift_recorded() -> None:
    """The prediction shift records mean/PSI vs the training predictions."""
    training_predictions = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    current_predictions = [0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85]
    shift = prediction_shift(training_predictions, current_predictions)
    assert shift is not None
    assert shift.mean_training == pytest.approx(0.5)
    assert shift.mean_current == pytest.approx(0.55)
    assert shift.psi is not None and shift.psi < 0.2  # stable


def test_prediction_shift_flags_large_move() -> None:
    """A large prediction-distribution move exceeds the alert threshold."""
    training_predictions = [0.1, 0.2, 0.3, 0.4]
    current_predictions = [0.9, 0.95, 0.97, 0.99]
    shift = prediction_shift(training_predictions, current_predictions)
    assert shift is not None
    assert shift.psi > PSI_ALERT_THRESHOLD


# ---------------------------------------------------------------------------
# Alert generation
# ---------------------------------------------------------------------------


def test_stable_fixture_does_not_alert() -> None:
    """A stable fixture produces no alerts."""
    training_features = {"f1": [float(i) for i in range(100)]}
    current_features = {"f1": [float(i) + 0.01 for i in range(100)]}
    # Realistic prediction distributions (a constant series would make
    # quantile binning degenerate — every value in one bin).
    training_predictions = [0.2 + 0.01 * i for i in range(50)]
    current_predictions = [0.21 + 0.01 * i for i in range(50)]

    report = run_drift_checks(
        training_features=training_features,
        current_features=current_features,
        training_predictions=training_predictions,
        current_predictions=current_predictions,
    )
    assert report.alerts == []
    assert report.has_alert is False


def test_drifted_fixture_triggers_alert() -> None:
    """A synthetic drift fixture triggers the PSI alert."""
    training_features = {"f1": [float(i) for i in range(100)]}
    current_features = {"f1": [float(i) + 50.0 for i in range(100)]}
    training_predictions = [0.2 + 0.01 * i for i in range(50)]
    current_predictions = [0.9 + 0.001 * i for i in range(50)]

    report = run_drift_checks(
        training_features=training_features,
        current_features=current_features,
        training_predictions=training_predictions,
        current_predictions=current_predictions,
    )
    assert report.has_alert is True
    assert any(alert.kind == "feature" and alert.feature == "f1" for alert in report.alerts)
    assert any(alert.kind == "prediction" for alert in report.alerts)


def test_alert_carries_psi_and_threshold() -> None:
    """Alerts carry the measured PSI and the threshold for the log line."""
    training = [float(i) for i in range(100)]
    current = [float(i) + 50.0 for i in range(100)]
    report = run_drift_checks(
        training_features={"f1": training},
        current_features={"f1": current},
        training_predictions=[0.3, 0.5, 0.7],
        current_predictions=[0.3, 0.5, 0.7],
    )
    feature_alerts = [a for a in report.alerts if a.kind == "feature"]
    assert len(feature_alerts) == 1
    alert = feature_alerts[0]
    assert alert.psi > PSI_ALERT_THRESHOLD
    assert alert.threshold == PSI_ALERT_THRESHOLD


def test_alert_is_loggable() -> None:
    """The alert renders a structured-log-friendly message."""
    alert = DriftAlert(kind="feature", feature="vol_1y", psi=0.35, threshold=0.2)
    text = str(alert)
    assert "vol_1y" in text
    assert "0.35" in text
    assert "0.2" in text


# ---------------------------------------------------------------------------
# Health flag integration
# ---------------------------------------------------------------------------


def test_report_health_flag_for_admin() -> None:
    """The report exposes a health flag for /admin/health consumers."""
    report = run_drift_checks(
        training_features={"f1": [1.0, 2.0]},
        current_features={"f1": [1.1, 2.1]},
        training_predictions=[0.5],
        current_predictions=[0.5],
    )
    assert report.health_status == "ok"

    drifted = run_drift_checks(
        training_features={"f1": [float(i) for i in range(100)]},
        current_features={"f1": [float(i) + 50.0 for i in range(100)]},
        training_predictions=[0.3, 0.5, 0.7],
        current_predictions=[0.3, 0.5, 0.7],
    )
    assert drifted.health_status == "drifted"


def test_mismatched_feature_keys_raise() -> None:
    """Current features missing a training feature is a caller bug."""
    with pytest.raises(DriftError):
        run_drift_checks(
            training_features={"f1": [1.0], "f2": [2.0]},
            current_features={"f1": [1.0]},
            training_predictions=[0.5],
            current_predictions=[0.5],
        )


def test_drift_alerts_logged(capsys: pytest.CaptureFixture[str]) -> None:
    """Drift alerts emit structured log lines (design §8.2 alert path).

    structlog renders to stdout (configure_logging binds basicConfig to
    sys.stdout), so the assertion reads captured stdout — the same
    pattern as the P0.3 logging tests.
    """
    from app.core.logging import configure_logging

    configure_logging("INFO")
    training_features = {"f1": [float(i) for i in range(100)]}
    current_features = {"f1": [float(i) + 50.0 for i in range(100)]}
    run_drift_checks(
        training_features=training_features,
        current_features=current_features,
        training_predictions=[0.3, 0.5, 0.7],
        current_predictions=[0.3, 0.5, 0.7],
    )
    captured = capsys.readouterr().out
    assert "model_drift_alert" in captured
