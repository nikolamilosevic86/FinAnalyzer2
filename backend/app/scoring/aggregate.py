"""Composite score aggregation (P2.1, design §6.7).

Pure functions — no I/O. Weight presets match design §6.7; a missing
pillar re-normalizes over the available weights, and > 3 missing pillars
make the composite N/A (the row greys out in the UI rather than showing
a fabricated score).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum

# Design §6.7: > 3 missing pillars → composite is N/A.
_MAX_MISSING_FOR_SCORE = 3

# Grade bands (design §6.7): A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35, E < 35.
GRADE_BANDS: list[tuple[int, str]] = [(80, "A"), (65, "B"), (50, "C"), (35, "D"), (0, "E")]


class WeightPreset(Enum):
    """Weight presets (design §6.7).

    Attributes:
        BALANCED: Default weights (0.25, 0.12, 0.22, 0.16, 0.13, 0.12).
        QUALITY_TILT: Quality raised to 0.32.
        VALUE_TILT: Value + Graham sum to 0.38, split evenly.
        SENTIMENT_TILT: Sentiment raised to 0.22.
    """

    BALANCED = "balanced"
    QUALITY_TILT = "quality_tilt"
    VALUE_TILT = "value_tilt"
    SENTIMENT_TILT = "sentiment_tilt"

    @property
    def weights(self) -> dict[str, float]:
        """The pillar → weight mapping for this preset."""
        return _PRESET_WEIGHTS[self]


# Pillar order: ml, value, quality, graham, sentiment, analysts.
_PRESET_WEIGHTS: dict[WeightPreset, dict[str, float]] = {
    WeightPreset.BALANCED: {
        "ml": 0.25,
        "value": 0.12,
        "quality": 0.22,
        "graham": 0.16,
        "sentiment": 0.13,
        "analysts": 0.12,
    },
    WeightPreset.QUALITY_TILT: {
        "ml": 0.20,
        "value": 0.10,
        "quality": 0.32,
        "graham": 0.14,
        "sentiment": 0.12,
        "analysts": 0.12,
    },
    WeightPreset.VALUE_TILT: {
        "ml": 0.20,
        "value": 0.19,
        "quality": 0.18,
        "graham": 0.19,
        "sentiment": 0.12,
        "analysts": 0.12,
    },
    WeightPreset.SENTIMENT_TILT: {
        "ml": 0.22,
        "value": 0.11,
        "quality": 0.20,
        "graham": 0.14,
        "sentiment": 0.22,
        "analysts": 0.11,
    },
}


@dataclass(frozen=True)
class AggregateResult:
    """Outcome of one composite aggregation."""

    score: float | None
    grade: str | None
    missing: list[str] = field(default_factory=list)
    renormalized: bool = False
    is_na: bool = False


def grade_for(score: Decimal | float | None) -> str | None:
    """Map a 0–100 composite score to its letter grade.

    Args:
        score: The composite score (None → None).

    Returns:
        One of ``A``–``E``, or None when the score is None.
    """
    if score is None:
        return None
    value = float(score)
    for threshold, grade in GRADE_BANDS:
        if value >= threshold:
            return grade
    return "E"


def aggregate(
    scores: dict[str, float | None],
    *,
    preset: WeightPreset = WeightPreset.BALANCED,
) -> AggregateResult:
    """Aggregate pillar scores into the composite (design §6.7).

    Args:
        scores: Pillar → normalized 0–100 score; None or absent = missing.
        preset: The weight preset to apply.

    Returns:
        An :class:`AggregateResult`; ``score`` is None when more than 3
        pillars are missing (``is_na`` True).
    """
    weights = preset.weights
    available = {
        pillar: weight for pillar, weight in weights.items() if scores.get(pillar) is not None
    }
    missing = sorted(pillar for pillar in weights if pillar not in available)

    if len(missing) > _MAX_MISSING_FOR_SCORE:
        return AggregateResult(
            score=None, grade=None, missing=missing, renormalized=True, is_na=True
        )

    total_weight = sum(available.values())
    if total_weight <= 0:
        return AggregateResult(
            score=None, grade=None, missing=missing, renormalized=True, is_na=True
        )

    weighted = sum(
        float(scores[pillar] or 0.0) * weight / total_weight for pillar, weight in available.items()
    )
    # Clamp: pillar scores are expected in [0, 100]; a raw value outside
    # (upstream bug or unnormalized input) must not leak into the composite.
    score = round(min(max(weighted, 0.0), 100.0), 2)
    renormalized = len(missing) > 0
    return AggregateResult(
        score=score,
        grade=grade_for(Decimal(str(score))),
        missing=missing,
        renormalized=renormalized,
        is_na=False,
    )
