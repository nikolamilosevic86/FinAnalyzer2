"""ML pillar integration tests (P3.5, design §6.1, principle 2).

- Pillar score = percentile of the predicted probability across the
  universe × 100 (design §6.1 output rule).
- Both models (RF reference + GBDT challenger) are shown; disagreement
  is visible, never averaged away (design principle 2).
- The paper-strict vs extended ablation flag is carried on the result.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app.ml.pillar import compute_ml_pillar
from app.ml.registry import ModelArtifact
from app.ml.train import FoldMetrics

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _artifact(name: str, version: str) -> ModelArtifact:
    """A registered artifact."""
    return ModelArtifact(
        model_name=name,
        model_version=version,
        feature_set_version="features-v1",
        mean_auc=0.72,
        fold_metrics=[
            FoldMetrics(
                train_year=2023,
                test_year=2024,
                auc=0.72,
                accuracy=0.65,
                precision=0.6,
                recall=0.6,
                n_train=500,
                n_test=100,
            )
        ],
        trained_at=date(2026, 12, 22),
        improvement=0.04,
    )


def _predictions(
    probs_by_ticker: dict[str, float],
    *,
    name: str = "random_forest",
    version: str = "random_forest-abc12345",
) -> dict[str, Decimal]:
    """Ticker → probability map for one model."""
    return {ticker: Decimal(str(round(prob, 6))) for ticker, prob in probs_by_ticker.items()}


# ---------------------------------------------------------------------------
# Percentile-of-probability scoring
# ---------------------------------------------------------------------------


def test_ml_pillar_percentile_of_probability() -> None:
    """The pillar score is the cross-sectional percentile of P × 100.

    Universe probabilities [0.1, 0.3, 0.5, 0.7, 0.9]; the 0.7 name sits
    at the 75th percentile (midpoint convention: (3 below + 0.5)/5).
    """
    probabilities = _predictions({"AAA": 0.1, "BBB": 0.3, "CCC": 0.5, "DDD": 0.7, "EEE": 0.9})
    result = compute_ml_pillar(
        ticker="DDD",
        model_predictions={"random_forest": probabilities},
        artifacts={"random_forest": _artifact("random_forest", "rf-v1")},
    )
    assert result.score is not None
    assert result.score == pytest.approx((3 + 0.5) / 5 * 100)


def test_ml_pillar_lowest_probability_scores_low() -> None:
    """The lowest-probability name scores near the bottom of the range."""
    probabilities = _predictions({"AAA": 0.1, "BBB": 0.5, "CCC": 0.9})
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": probabilities},
        artifacts={"random_forest": _artifact("random_forest", "rf-v1")},
    )
    assert result.score is not None
    assert result.score < 50.0


def test_ml_pillar_single_name_gets_neutral() -> None:
    """A one-name universe gets the midpoint percentile (50)."""
    probabilities = _predictions({"AAA": 0.42})
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": probabilities},
        artifacts={"random_forest": _artifact("random_forest", "rf-v1")},
    )
    assert result.score == pytest.approx(50.0)


def test_ml_pillar_missing_ticker_is_na() -> None:
    """A ticker with no prediction is N/A with reason (never fabricated)."""
    probabilities = _predictions({"AAA": 0.5})
    result = compute_ml_pillar(
        ticker="ZZZ",
        model_predictions={"random_forest": probabilities},
        artifacts={"random_forest": _artifact("random_forest", "rf-v1")},
    )
    assert result.score is None
    assert result.is_na is True
    assert "reason" in result.detail


def test_ml_pillar_no_models_is_na() -> None:
    """No model predictions at all → N/A with reason."""
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={},
        artifacts={},
    )
    assert result.score is None
    assert result.is_na is True


# ---------------------------------------------------------------------------
# Both models shown; disagreement visible
# ---------------------------------------------------------------------------


def test_both_models_shown_when_disagree() -> None:
    """RF and GBDT outputs are both in the detail — never averaged away.

    Design principle 2: when the models disagree, the user sees it.
    """
    rf = _predictions({"AAA": 0.2, "BBB": 0.8})
    lgbm = _predictions({"AAA": 0.8, "BBB": 0.2}, name="lightgbm", version="lgbm-v1")
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": rf, "lightgbm": lgbm},
        artifacts={
            "random_forest": _artifact("random_forest", "rf-v1"),
            "lightgbm": _artifact("lightgbm", "lgbm-v1"),
        },
    )
    assert result.score is not None
    models = result.detail["models"]
    assert set(models) == {"random_forest", "lightgbm"}
    assert models["random_forest"]["probability"] == pytest.approx(0.2)
    assert models["lightgbm"]["probability"] == pytest.approx(0.8)
    assert result.detail["disagreement"] is True


def test_agreement_flag_when_models_align() -> None:
    """When both models agree, the disagreement flag is False."""
    rf = _predictions({"AAA": 0.7, "BBB": 0.3})
    lgbm = _predictions({"AAA": 0.72, "BBB": 0.28}, name="lightgbm", version="lgbm-v1")
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": rf, "lightgbm": lgbm},
        artifacts={
            "random_forest": _artifact("random_forest", "rf-v1"),
            "lightgbm": _artifact("lightgbm", "lgbm-v1"),
        },
    )
    assert result.detail["disagreement"] is False


def test_disagreement_threshold_is_documented() -> None:
    """Disagreement = |P_rf − P_lgbm| > 0.2 (documented band)."""
    rf = _predictions({"AAA": 0.5})
    lgbm = _predictions({"AAA": 0.75}, name="lightgbm", version="lgbm-v1")
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": rf, "lightgbm": lgbm},
        artifacts={
            "random_forest": _artifact("random_forest", "rf-v1"),
            "lightgbm": _artifact("lightgbm", "lgbm-v1"),
        },
    )
    assert result.detail["disagreement"] is True  # |0.5 − 0.75| = 0.25 > 0.2


def test_single_model_scores_without_disagreement() -> None:
    """One model only → no disagreement flag noise, model still shown."""
    rf = _predictions({"AAA": 0.6, "BBB": 0.4})
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": rf},
        artifacts={"random_forest": _artifact("random_forest", "rf-v1")},
    )
    assert result.score is not None
    assert result.detail["disagreement"] is False
    assert set(result.detail["models"]) == {"random_forest"}


# ---------------------------------------------------------------------------
# Ablation flag
# ---------------------------------------------------------------------------


def test_paper_strict_vs_extended_ablation_flag() -> None:
    """The result carries the ablation flag (paper-strict vs extended)."""
    probabilities = _predictions({"AAA": 0.5, "BBB": 0.6})
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": probabilities},
        artifacts={"random_forest": _artifact("random_forest", "rf-v1")},
        ablation="extended",
    )
    assert result.detail["ablation"] == "extended"


def test_ablation_default_is_extended() -> None:
    """The default feature set is the extended one (§6.1 modernization)."""
    probabilities = _predictions({"AAA": 0.5})
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": probabilities},
        artifacts={"random_forest": _artifact("random_forest", "rf-v1")},
    )
    assert result.detail["ablation"] == "extended"


def test_model_versions_in_detail() -> None:
    """Each model entry carries its version (provenance in the UI)."""
    rf = _predictions({"AAA": 0.5})
    result = compute_ml_pillar(
        ticker="AAA",
        model_predictions={"random_forest": rf},
        artifacts={"random_forest": _artifact("random_forest", "rf-v9")},
    )
    assert result.detail["models"]["random_forest"]["model_version"] == "rf-v9"
