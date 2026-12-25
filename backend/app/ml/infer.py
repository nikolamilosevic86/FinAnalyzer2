"""Batch inference + SHAP explanations (P3.4, design §6.1).

Scores the current universe with a registered model during scoring runs:
``P(up ≥10% in 1y)`` ∈ [0,1] per ticker, the BUY/HOLD/AVOID label band,
and the top-5 SHAP feature contributions for the explainability panel.

Inference is deterministic for a fixed model + feature matrix, and every
output row carries the model version + feature-set version (provenance —
a prediction is only meaningful for the feature definition it was
trained on).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import numpy as np
import shap

from app.ml.features import FeatureMatrix
from app.ml.registry import ModelArtifact

# Label bands (design §6.1): BUY if P ≥ 0.6, HOLD 0.4–0.6, AVOID < 0.4.
LABEL_BANDS: dict[str, float] = {"buy": 0.6, "hold_lower": 0.4}

# Top-N SHAP contributions serialized per output row.
_SHAP_TOP_N = 5


class InferenceError(ValueError):
    """Inference cannot run with the given model/matrix combination."""


@dataclass(frozen=True)
class PredictionOutput:
    """One model's output for one ticker (maps to ``model_output``)."""

    ticker: str
    model_name: str
    model_version: str
    feature_set_version: str
    probability: Decimal
    label: str
    shap_top5: list[dict[str, Any]]


def label_for_probability(probability: float) -> str:
    """Map a probability to its BUY/HOLD/AVOID band (design §6.1).

    Args:
        probability: Predicted probability in [0, 1].

    Returns:
        ``BUY`` (≥ 0.6), ``HOLD`` (0.4–0.6, inclusive lower bound), or
        ``AVOID`` (< 0.4).
    """
    if probability >= LABEL_BANDS["buy"]:
        return "BUY"
    if probability >= LABEL_BANDS["hold_lower"]:
        return "HOLD"
    return "AVOID"


def _positive_class_shap(model: Any, x: np.ndarray) -> np.ndarray:
    """SHAP values of the positive class for every row (one explainer for the batch)."""
    shap_values = shap.TreeExplainer(model).shap_values(x, check_additivity=False)
    # Binary RF: (n_samples, n_features, n_classes) in newer shap, a list of two
    # (n, f) arrays in older versions.
    if isinstance(shap_values, list):
        return np.asarray(shap_values[1])
    return shap_values[:, :, 1] if shap_values.ndim == 3 else np.asarray(shap_values)


def _shap_top5(row: np.ndarray, feature_names: list[str]) -> list[dict[str, Any]]:
    """Top-N SHAP contributions for one row, by magnitude, descending.

    Contributions are keyed by feature name (never bare indices — the explainability
    contract).
    """
    order = np.argsort(-np.abs(row))[:_SHAP_TOP_N]
    return [
        {"feature": feature_names[int(index)], "contribution": float(row[int(index)])}
        for index in order
    ]


def predict_batch(
    model: Any,
    artifact: ModelArtifact,
    matrix: FeatureMatrix,
) -> list[PredictionOutput]:
    """Score a feature matrix with a registered model.

    Args:
        model: A fitted tree-based classifier (predict_proba + SHAP
            TreeExplainer compatible).
        artifact: The registered artifact (provenance source).
        matrix: The feature matrix; its ``feature_set_version`` must
            match the artifact's.

    Returns:
        One :class:`PredictionOutput` per matrix row, in row order.

    Raises:
        InferenceError: When the matrix is empty or its feature-set
            version differs from the artifact's (a prediction from a
            mismatched feature definition would be meaningless).
    """
    if not matrix.values:
        raise InferenceError("cannot run inference on an empty feature matrix")
    if matrix.feature_set_version != artifact.feature_set_version:
        raise InferenceError(
            f"feature set mismatch: matrix {matrix.feature_set_version!r} vs "
            f"model {artifact.feature_set_version!r}"
        )

    x = np.array(
        [[np.nan if value is None else value for value in row] for row in matrix.values],
        dtype=np.float64,
    )

    proba = model.predict_proba(x)
    probabilities = proba[:, 1] if proba.shape[1] > 1 else proba[:, 0]

    outputs: list[PredictionOutput] = []
    contributions = _positive_class_shap(model, x)
    for position, ticker in enumerate(matrix.tickers):
        shap_top5 = _shap_top5(np.asarray(contributions[position]).ravel(), list(matrix.columns))
        probability = float(probabilities[position])
        outputs.append(
            PredictionOutput(
                ticker=ticker,
                model_name=artifact.model_name,
                model_version=artifact.model_version,
                feature_set_version=artifact.feature_set_version,
                probability=Decimal(str(round(probability, 6))),
                label=label_for_probability(probability),
                shap_top5=shap_top5,
            )
        )
    return outputs
