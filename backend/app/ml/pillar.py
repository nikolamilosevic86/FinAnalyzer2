"""ML pillar (P3.5, design §6.1, principle 2).

Pillar score = cross-sectional percentile of the model's predicted
probability ``P(up ≥10% in 1y)`` × 100 (design §6.1 output rule).

Both models — the Random Forest reference and the LightGBM challenger —
are always shown in the detail; when they disagree (|ΔP| > 0.2) the
disagreement flag is set and **never averaged away** (design principle
2: the user sees what the models said, including the conflict).

The ``ablation`` flag records which feature set produced the
predictions: ``paper_strict`` (the original 8 features) or ``extended``
(the §6.1 modernization, the default).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.scoring.normalize import percentile_normalize

# Disagreement band: |P_rf − P_lgbm| above this counts as a visible
# disagreement (design principle 2).
_DISAGREEMENT_THRESHOLD = 0.2

# Ablation modes (design §6.1): the paper's 8 features vs the extension.
ABLATION_PAPER_STRICT = "paper_strict"
ABLATION_EXTENDED = "extended"


@dataclass(frozen=True)
class PillarResult:
    """Outcome of one pillar computation."""

    score: float | None
    is_na: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


def compute_ml_pillar(
    *,
    ticker: str,
    model_predictions: dict[str, dict[str, Decimal]],
    artifacts: dict[str, Any],
    ablation: str = ABLATION_EXTENDED,
) -> PillarResult:
    """Compute the ML pillar score for one name.

    Args:
        ticker: The name to score.
        model_predictions: Model name → ticker → predicted probability
            (from :func:`app.ml.infer.predict_batch` outputs).
        artifacts: Model name → registered :class:`ModelArtifact`
            (provenance: version per model in the detail).
        ablation: Which feature set produced the predictions
            (``paper_strict`` or ``extended``).

    Returns:
        A :class:`PillarResult` whose score is the percentile of the
        reference model's probability across the universe × 100, with
        every model's probability + version in the detail. N/A with
        reason when the ticker has no prediction or no model ran.
    """
    if not model_predictions:
        return PillarResult(
            score=None,
            is_na=True,
            detail={"reason": "no ML model predictions available", "ablation": ablation},
        )

    # The reference model (Random Forest, the paper's method) drives the
    # pillar score; the challenger is shown alongside.
    reference = (
        "random_forest" if "random_forest" in model_predictions else next(iter(model_predictions))
    )
    reference_predictions = model_predictions[reference]
    probability = reference_predictions.get(ticker)
    if probability is None:
        return PillarResult(
            score=None,
            is_na=True,
            detail={
                "reason": f"no {reference} prediction for {ticker}",
                "ablation": ablation,
            },
        )

    cross_section = [float(value) for value in reference_predictions.values()]
    score = round(percentile_normalize(cross_section, float(probability)), 2)

    models: dict[str, dict[str, Any]] = {}
    for name, predictions in model_predictions.items():
        value = predictions.get(ticker)
        artifact = artifacts.get(name)
        models[name] = {
            "probability": None if value is None else float(value),
            "model_version": getattr(artifact, "model_version", None),
        }

    probabilities_shown = [
        entry["probability"] for entry in models.values() if entry["probability"] is not None
    ]
    disagreement = (
        len(probabilities_shown) > 1
        and max(probabilities_shown) - min(probabilities_shown) > _DISAGREEMENT_THRESHOLD
    )

    return PillarResult(
        score=score,
        detail={
            "models": models,
            "reference_model": reference,
            "disagreement": disagreement,
            "ablation": ablation,
            "probability": float(probability),
        },
    )
