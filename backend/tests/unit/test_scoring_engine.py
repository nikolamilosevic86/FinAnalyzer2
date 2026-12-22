"""Normalization & aggregation engine tests (P2.1, design §6.7).

Pure functions, no I/O. Golden reference values are hand-computed.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from app.scoring.aggregate import (
    GRADE_BANDS,
    WeightPreset,
    aggregate,
    grade_for,
)
from app.scoring.normalize import percentile_normalize, winsorize

# --- percentile normalization -------------------------------------------------


def test_percentile_normalization_matches_reference() -> None:
    """Percentile of a value in a known series matches hand computation.

    Series [10, 20, 30, 40, 50]: value 30 has 2 of 5 below → 40th pct
    (midpoint method: (2 + 0.5·1) / 5 = 0.5 → 50). We pin the midpoint
    convention: pct = (count_below + 0.5·count_equal) / n.
    """
    series = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert percentile_normalize(series, 30.0) == pytest.approx(50.0)
    assert percentile_normalize(series, 10.0) == pytest.approx(10.0)
    assert percentile_normalize(series, 50.0) == pytest.approx(90.0)


def test_percentile_normalization_single_value_is_neutral() -> None:
    """A single-element series maps its only value to the neutral 50."""
    assert percentile_normalize([42.0], 42.0) == 50.0


def test_percentile_output_bounded_0_100() -> None:
    """Output is always within [0, 100] for arbitrary valid inputs."""
    series = [1.0, 2.0, 3.0]
    for value in (-100.0, 0.0, 2.0, 100.0, 1e9):
        assert 0.0 <= percentile_normalize(series, value) <= 100.0


# --- winsorization ------------------------------------------------------------


def test_winsorization_at_1st_99th() -> None:
    """Values beyond the 1st/99th percentile are clipped to the bounds."""
    series = [float(i) for i in range(1, 101)]  # 1..100
    winsorized = winsorize(series, lower=1.0, upper=99.0)
    assert min(winsorized) == pytest.approx(1.0)
    assert max(winsorized) == pytest.approx(99.0)
    # Interior values unchanged
    assert winsorized[50] == pytest.approx(51.0)


def test_winsorization_preserves_length() -> None:
    """Winsorizing never drops observations."""
    series = [float(i) for i in range(50)]
    assert len(winsorize(series)) == len(series)


# --- aggregation --------------------------------------------------------------


def test_missing_pillar_renormalizes_weights() -> None:
    """A missing pillar's weight is redistributed over available pillars.

    Balanced weights (0.25, 0.12, 0.22, 0.16, 0.13, 0.12) with ML missing:
    remaining sum = 0.75; Value contributes 0.12/0.75 · its score.
    """
    scores = {
        "value": 60.0,
        "quality": 80.0,
        "graham": 40.0,
        "sentiment": 50.0,
        "analysts": 70.0,
    }
    result = aggregate(scores, preset=WeightPreset.BALANCED)
    # Weighted mean with renormalized weights:
    # (0.12·60 + 0.22·80 + 0.16·40 + 0.13·50 + 0.12·70) / 0.75
    expected = (7.2 + 17.6 + 6.4 + 6.5 + 8.4) / 0.75
    assert result.score == pytest.approx(expected, abs=0.01)  # rounded to 2dp
    assert result.missing == ["ml"]
    assert result.renormalized is True


def test_more_than_three_missing_is_na() -> None:
    """With > 3 pillars missing the composite is N/A (design §6.7)."""
    scores = {"value": 60.0, "quality": 80.0}
    result = aggregate(scores, preset=WeightPreset.BALANCED)
    assert result.score is None
    assert result.is_na is True
    assert len(result.missing) == 4


def test_full_scores_no_renormalization() -> None:
    """All six pillars present → plain weighted mean, no renormalization."""
    scores = {
        "ml": 50.0,
        "value": 50.0,
        "quality": 50.0,
        "graham": 50.0,
        "sentiment": 50.0,
        "analysts": 50.0,
    }
    result = aggregate(scores, preset=WeightPreset.BALANCED)
    assert result.score == pytest.approx(50.0)
    assert result.renormalized is False
    assert result.missing == []


def test_grade_bands_a_to_e() -> None:
    """Grade bands: A ≥ 80, B ≥ 65, C ≥ 50, D ≥ 35, E < 35."""
    assert grade_for(Decimal("95")) == "A"
    assert grade_for(Decimal("80")) == "A"
    assert grade_for(Decimal("79.9")) == "B"
    assert grade_for(Decimal("65")) == "B"
    assert grade_for(Decimal("64.9")) == "C"
    assert grade_for(Decimal("50")) == "C"
    assert grade_for(Decimal("49.9")) == "D"
    assert grade_for(Decimal("35")) == "D"
    assert grade_for(Decimal("34.9")) == "E"
    assert grade_for(Decimal("0")) == "E"


def test_grade_bands_are_ordered_and_covered() -> None:
    """The band table covers 0–100 contiguously."""
    assert GRADE_BANDS[0][0] == 80
    assert GRADE_BANDS[-1][0] == 0
    assert [band[1] for band in GRADE_BANDS] == ["A", "B", "C", "D", "E"]


def test_weight_presets_match_design() -> None:
    """Presets match design §6.7: Balanced default, tilts as specified."""
    assert WeightPreset.BALANCED.weights["ml"] == pytest.approx(0.25)
    assert WeightPreset.QUALITY_TILT.weights["quality"] == pytest.approx(0.32)
    assert WeightPreset.VALUE_TILT.weights["value"] + WeightPreset.VALUE_TILT.weights[
        "graham"
    ] == pytest.approx(0.38)
    assert WeightPreset.SENTIMENT_TILT.weights["sentiment"] == pytest.approx(0.22)
    # Every preset's weights sum to 1.
    for preset in WeightPreset:
        assert sum(preset.weights.values()) == pytest.approx(1.0)


# --- property test: output always in [0, 100] ---------------------------------


def test_aggregate_output_always_bounded() -> None:
    """For arbitrary valid pillar scores the composite stays in [0, 100]."""
    for value in (-50.0, 0.0, 33.3, 100.0, 250.0):
        scores = dict.fromkeys(("ml", "value", "quality", "graham", "sentiment", "analysts"), value)
        result = aggregate(scores, preset=WeightPreset.BALANCED)
        assert result.score is not None
        assert 0.0 <= result.score <= 100.0
