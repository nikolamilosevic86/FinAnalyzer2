"""Batch inference + SHAP explanation tests (P3.4, design §6.1).

- Inference uses the registered model version (provenance in every row).
- Probabilities are in [0, 1].
- Labels: BUY if P ≥ 0.6, HOLD 0.4–0.6, AVOID < 0.4 (design §6.1).
- Top-5 SHAP feature contributions are serialized with each output.
- Inference is deterministic for a fixed model + features.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from app.ml.features import FEATURE_COLUMNS, FeatureMatrix
from app.ml.infer import (
    LABEL_BANDS,
    InferenceError,
    label_for_probability,
    predict_batch,
)
from app.ml.registry import ModelArtifact
from app.ml.train import FoldMetrics

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _artifact() -> ModelArtifact:
    """A registered artifact (gates pre-passed)."""
    return ModelArtifact(
        model_name="random_forest",
        model_version="random_forest-abc12345",
        feature_set_version="features-v2",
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


def _matrix(n: int = 12) -> FeatureMatrix:
    """A small feature matrix with varied values."""
    rng = np.random.default_rng(42)
    values = rng.uniform(0, 1, size=(n, len(FEATURE_COLUMNS))).tolist()
    return FeatureMatrix(
        feature_set_version="features-v2",
        columns=list(FEATURE_COLUMNS),
        tickers=[f"T{i:02d}" for i in range(n)],
        as_of_dates=[date(2026, 12, 18)] * n,
        values=values,
    )


def _fitted_model(matrix: FeatureMatrix):
    """A tiny RF fitted on synthetic labels aligned with the matrix."""
    from sklearn.ensemble import RandomForestClassifier

    x = np.array([[np.nan if v is None else v for v in row] for row in matrix.values])
    # A learnable signal: first feature drives the label.
    y = (np.array([row[0] for row in matrix.values]) > 0.5).astype(int)
    model = RandomForestClassifier(n_estimators=50, random_state=7, n_jobs=1)
    model.fit(x, y)
    return model


# ---------------------------------------------------------------------------
# Label bands
# ---------------------------------------------------------------------------


def test_label_bands_buy_hold_avoid() -> None:
    """BUY ≥ 0.6, HOLD 0.4–0.6, AVOID < 0.4 (design §6.1)."""
    assert label_for_probability(0.9) == "BUY"
    assert label_for_probability(0.6) == "BUY"  # inclusive lower bound
    assert label_for_probability(0.5) == "HOLD"
    assert label_for_probability(0.4) == "HOLD"  # inclusive lower bound
    assert label_for_probability(0.39) == "AVOID"
    assert label_for_probability(0.1) == "AVOID"


def test_label_bands_documented() -> None:
    """The band constants are exported for the UI copy."""
    assert LABEL_BANDS == {"buy": 0.6, "hold_lower": 0.4}


# ---------------------------------------------------------------------------
# Batch prediction
# ---------------------------------------------------------------------------


def test_inference_uses_registered_model_version() -> None:
    """Every output row carries the artifact's model version + name."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    assert len(outputs) == len(matrix.tickers)
    for output in outputs:
        assert output.model_name == "random_forest"
        assert output.model_version == "random_forest-abc12345"
        assert output.feature_set_version == "features-v2"


def test_probability_in_0_1() -> None:
    """All predicted probabilities are within [0, 1]."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    for output in outputs:
        assert output.probability is not None
        assert 0.0 <= float(output.probability) <= 1.0


def test_inference_deterministic_for_fixed_model_and_features() -> None:
    """Same model + matrix → identical outputs (reproducibility)."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    first = predict_batch(model, _artifact(), matrix)
    second = predict_batch(model, _artifact(), matrix)
    assert [(o.ticker, o.probability, o.label) for o in first] == [
        (o.ticker, o.probability, o.label) for o in second
    ]


def test_inference_row_order_matches_matrix() -> None:
    """Outputs align with the matrix row order (ticker mapping safe)."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    assert [o.ticker for o in outputs] == matrix.tickers


def test_inference_rejects_feature_set_mismatch() -> None:
    """A matrix built with a different feature set is a typed error."""
    matrix = _matrix()
    mismatched = FeatureMatrix(
        feature_set_version="features-v1",
        columns=matrix.columns,
        tickers=matrix.tickers,
        as_of_dates=matrix.as_of_dates,
        values=matrix.values,
    )
    model = _fitted_model(matrix)
    with pytest.raises(InferenceError):
        predict_batch(model, _artifact(), mismatched)


def test_inference_rejects_empty_matrix() -> None:
    """An empty matrix is a caller bug — typed error."""
    empty = FeatureMatrix(
        feature_set_version="features-v2",
        columns=list(FEATURE_COLUMNS),
        tickers=[],
        as_of_dates=[],
        values=[],
    )
    matrix = _matrix()
    model = _fitted_model(matrix)
    with pytest.raises(InferenceError):
        predict_batch(model, _artifact(), empty)


# ---------------------------------------------------------------------------
# SHAP explanations
# ---------------------------------------------------------------------------


def test_shap_top5_features_serialized() -> None:
    """Each output carries the top-5 SHAP contributions as JSON-ready dicts."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    for output in outputs:
        assert output.shap_top5 is not None
        assert len(output.shap_top5) == 5
        for entry in output.shap_top5:
            assert set(entry) == {"feature", "contribution"}
            assert entry["feature"] in FEATURE_COLUMNS
            assert isinstance(entry["contribution"], float)


def test_shap_contributions_sorted_by_magnitude() -> None:
    """The top-5 are the largest-magnitude contributions, descending."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    for output in outputs:
        magnitudes = [abs(entry["contribution"]) for entry in output.shap_top5]
        assert magnitudes == sorted(magnitudes, reverse=True)


def test_shap_uses_feature_names_not_indices() -> None:
    """Contributions are keyed by feature name (explainability contract)."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    names = {entry["feature"] for output in outputs for entry in output.shap_top5}
    assert names and names <= set(FEATURE_COLUMNS)


def test_label_matches_probability_band() -> None:
    """The emitted label is consistent with the emitted probability."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    for output in outputs:
        assert output.label == label_for_probability(float(output.probability))


def test_probability_stored_as_decimal() -> None:
    """The probability is a Decimal (DB Numeric(8,6) round-trip safe)."""
    matrix = _matrix()
    model = _fitted_model(matrix)
    outputs = predict_batch(model, _artifact(), matrix)
    for output in outputs:
        assert isinstance(output.probability, Decimal)


def test_missing_values_reach_the_model_as_missing_not_zero() -> None:
    """A NaN must not be scored like a real 0 (which would read as 'no earnings')."""
    from sklearn.ensemble import RandomForestClassifier

    columns = list(FEATURE_COLUMNS)
    x = np.zeros((40, len(columns)))
    x[:20, 0] = np.nan  # missing → positive in training
    y = np.array([1] * 20 + [0] * 20)
    model = RandomForestClassifier(n_estimators=20, random_state=1).fit(x, y)
    matrix = FeatureMatrix(
        feature_set_version="features-v2",
        columns=columns,
        tickers=["MISSING", "ZERO"],
        as_of_dates=[date(2026, 12, 18)] * 2,
        values=[[None] + [0.0] * (len(columns) - 1), [0.0] * len(columns)],
    )

    missing, zero = predict_batch(model, _artifact(), matrix)

    assert missing.probability > Decimal("0.8")
    assert zero.probability < Decimal("0.2")
