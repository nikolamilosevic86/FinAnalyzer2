"""Rule-based narrative engine tests (P6.1, design §7.4).

The narrative service turns structured scoring data into hedged,
rule-based text — deterministic (same input → same output), grounded
(every number in the output exists in the payload), and safe (no
prediction/advice phrasing). Zero external calls.

Golden-file tests pin full narratives for fixture inputs; the grounding
validator rejects any number not present in the payload.
"""

from __future__ import annotations

import pytest
from app.nlp.narrative import (
    NarrativeError,
    build_narrative,
    validate_grounding,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _payload() -> dict[str, object]:
    """A structured scoring payload in the narrative service's input shape."""
    return {
        "ticker": "AAPL",
        "name": "Apple",
        "composite": {"score": 72.5, "grade": "B", "rank": 3, "rank_change": -2},
        "pillars": {
            "ml": 70.0,
            "value": 60.0,
            "quality": 85.0,
            "graham": 40.0,
            "sentiment": 55.0,
            "analysts": 50.0,
        },
        "graham": {
            "intrinsic_v": 150.0,
            "price": 102.0,
            "margin_of_safety": 0.32,
            "eps": 6.0,
        },
        "sentiment_snapshot": {
            "recency_weighted": 0.2,
            "risk_flag": False,
            "low_coverage": False,
            "coverage_count": 12,
        },
        "model_votes": [
            {"model_name": "random_forest", "probability": 0.7, "label": "BUY"},
            {"model_name": "lightgbm", "probability": 0.55, "label": "HOLD"},
        ],
        "upcoming_earnings": [{"earnings_date": "2027-01-28"}],
    }


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_same_input_same_output() -> None:
    """The narrative is a pure function of the payload (no clock, no RNG)."""
    first = build_narrative(_payload())
    second = build_narrative(_payload())
    assert first == second


# ---------------------------------------------------------------------------
# Template selection
# ---------------------------------------------------------------------------


def test_quality_strength_template_selected() -> None:
    """A standout quality pillar surfaces as a strength sentence."""
    narrative = build_narrative(_payload())
    assert any("quality" in sentence.lower() for sentence in narrative["strengths"])


def test_valuation_concern_template_selected() -> None:
    """A weak Graham pillar surfaces as a concern sentence."""
    narrative = build_narrative(_payload())
    assert any(
        "valuation" in sentence.lower() or "graham" in sentence.lower()
        for sentence in narrative["risks"]
    )


# ---------------------------------------------------------------------------
# Hedged phrasing
# ---------------------------------------------------------------------------


def test_hedged_phrasing_enforced() -> None:
    """No prediction/advice patterns anywhere in the output."""
    banned = [
        "will rise",
        "will fall",
        "will increase",
        "will decrease",
        "buy now",
        "sell now",
        "guaranteed",
        "you should buy",
        "you should sell",
        "strong buy recommendation",
        "is a buy",
        "is a sell",
    ]
    narrative = build_narrative(_payload())
    text = " ".join(
        [
            narrative["short_term"],
            narrative["long_term"],
            *narrative["strengths"],
            *narrative["risks"],
        ]
    ).lower()
    for pattern in banned:
        assert pattern not in text, f"banned phrase {pattern!r} in narrative"


# ---------------------------------------------------------------------------
# Grounding
# ---------------------------------------------------------------------------


def test_numbers_in_output_exist_in_payload() -> None:
    """Every number in the narrative exists in the payload (grounding)."""
    payload = _payload()
    narrative = build_narrative(payload)
    text = " ".join(
        [
            narrative["short_term"],
            narrative["long_term"],
            *narrative["strengths"],
            *narrative["risks"],
        ]
    )
    # Every numeric token in the text must appear somewhere in the payload.
    import re

    numbers = re.findall(r"\d+(?:\.\d+)?", text)
    payload_text = str(payload)
    for number in numbers:
        assert number in payload_text, f"ungrounded number {number!r} in narrative"


def test_grounding_validator_rejects_ungrounded_number() -> None:
    """The validator rejects text carrying numbers absent from the payload."""
    with pytest.raises(NarrativeError):
        validate_grounding("The score is 99.7 today.", _payload())


def test_grounding_validator_accepts_grounded_text() -> None:
    """Text whose numbers all exist in the payload passes."""
    validate_grounding("The composite score is 72.5 (grade B).", _payload())


# ---------------------------------------------------------------------------
# Output schema
# ---------------------------------------------------------------------------


def test_output_schema_shape() -> None:
    """The narrative carries {short_term, long_term, risks[], confidence}."""
    narrative = build_narrative(_payload())
    assert set(narrative) == {"short_term", "long_term", "strengths", "risks", "confidence"}
    assert isinstance(narrative["short_term"], str)
    assert isinstance(narrative["long_term"], str)
    assert isinstance(narrative["strengths"], list)
    assert isinstance(narrative["risks"], list)
    assert narrative["confidence"] in ("high", "medium", "low")


def test_confidence_reflects_pillar_coverage() -> None:
    """Fewer scored pillars → lower confidence label."""
    full = build_narrative(_payload())
    partial_payload = _payload()
    partial_payload["pillars"] = {"quality": 85.0}  # 1 of 6
    partial = build_narrative(partial_payload)
    assert full["confidence"] == "high"
    assert partial["confidence"] == "low"


def test_disagreement_reported_not_averaged() -> None:
    """Diverging model votes surface as a risk sentence (principle 2)."""
    payload = _payload()
    payload["model_votes"] = [
        {"model_name": "random_forest", "probability": 0.2, "label": "AVOID"},
        {"model_name": "lightgbm", "probability": 0.85, "label": "BUY"},
    ]
    narrative = build_narrative(payload)
    assert any("disagree" in sentence.lower() for sentence in narrative["risks"])


def test_empty_payload_rejected() -> None:
    """An empty payload is a caller bug — typed error, not empty text."""
    with pytest.raises(NarrativeError):
        build_narrative({})


# ---------------------------------------------------------------------------
# Golden files
# ---------------------------------------------------------------------------


def test_golden_narrative_full_payload() -> None:
    """The full-payload narrative matches the committed golden text."""
    narrative = build_narrative(_payload())
    assert narrative["short_term"] == (
        "Apple has 1 upcoming earnings event on 2027-01-28. Recent news "
        "sentiment is mildly positive (recency-weighted 0.2 across 12 scored "
        "articles). Historically, earnings events move prices; the model "
        "makes no prediction about the outcome."
    )
    assert narrative["long_term"] == (
        "The composite score is 72.5 (grade B, rank 3, down 2 places vs the "
        "previous run). The ML models estimate a 0.7 and 0.55 probability of "
        "a 10% or larger one-year gain. These are model estimates from "
        "historical patterns, not predictions."
    )


def test_golden_narrative_minimal_payload() -> None:
    """A minimal payload degrades to hedged N/A sentences, never invented data."""
    payload = {
        "ticker": "JPM",
        "name": "JPMorgan",
        "composite": None,
        "pillars": {},
        "graham": None,
        "sentiment_snapshot": {
            "recency_weighted": 0.0,
            "risk_flag": False,
            "low_coverage": True,
            "coverage_count": 0,
        },
        "model_votes": [],
        "upcoming_earnings": [],
    }
    narrative = build_narrative(payload)
    assert "no scoring run" in narrative["long_term"].lower()
    assert "no recent news" in narrative["short_term"].lower()
    assert narrative["confidence"] == "low"
