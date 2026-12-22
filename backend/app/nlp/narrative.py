"""Rule-based narrative engine (P6.1, design §7.4).

Turns structured scoring data into hedged, rule-based text:

- **Deterministic**: a pure function of the payload — no clock, no RNG,
  no external calls. Same input → byte-identical output (golden-file
  tested like the scoring math).
- **Grounded**: every number in the output must exist in the payload;
  the grounding validator rejects any narrative carrying an ungrounded
  number (a hallucinated figure is worse than no figure, §4.3).
- **Hedged**: template library enforces "model estimates" /
  "historically" phrasing — never predictions or advice. The banned-
  phrase list is enforced by tests.

Output schema: ``{short_term, long_term, strengths[], risks[],
confidence}`` where confidence reflects pillar coverage (n/6).
"""

from __future__ import annotations

import re
from typing import Any

# Banned phrasing (design §7.4): predictions and advice never appear.
_BANNED_PATTERNS: tuple[str, ...] = (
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
)

# Confidence bands by pillar coverage (n of 6).
_HIGH_CONFIDENCE_PILLARS = 5
_MEDIUM_CONFIDENCE_PILLARS = 3

# Model-vote disagreement band (design principle 2).
_DISAGREEMENT_THRESHOLD = 0.2

# Sentiment wording bands (§6.4 display rules).
_SENTIMENT_BANDS: tuple[tuple[float, str], ...] = (
    (0.4, "positive"),
    (0.15, "mildly positive"),
    (-0.15, "broadly neutral"),
    (-0.4, "mildly negative"),
    (-1.1, "negative"),
)

# Number token pattern for the grounding check.
_NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")


class NarrativeError(ValueError):
    """The narrative cannot be built from (or grounded in) the payload."""


def validate_grounding(text: str, payload: dict[str, Any]) -> None:
    """Reject text carrying numbers absent from the payload.

    Args:
        text: The narrative text to check.
        payload: The structured data the text was built from.

    Raises:
        NarrativeError: When a number in the text does not appear in the
            payload (a hallucinated figure).
    """
    payload_text = str(payload)
    for number in _NUMBER_PATTERN.findall(text):
        if number not in payload_text:
            raise NarrativeError(f"ungrounded number {number!r} not in payload")


def _sentiment_word(score: float) -> str:
    """The hedged wording band for a sentiment score."""
    for threshold, word in _SENTIMENT_BANDS:
        if score >= threshold:
            return word
    return "negative"


def _confidence_label(pillar_count: int) -> str:
    """The confidence label for n scored pillars (of 6)."""
    if pillar_count >= _HIGH_CONFIDENCE_PILLARS:
        return "high"
    if pillar_count >= _MEDIUM_CONFIDENCE_PILLARS:
        return "medium"
    return "low"


def _short_term(payload: dict[str, Any]) -> str:
    """The short-term paragraph: earnings catalysts + news sentiment."""
    name = str(payload.get("name") or payload.get("ticker") or "The company")
    sentences: list[str] = []

    events = payload.get("upcoming_earnings") or []
    if events:
        first = events[0]
        date = str(first.get("earnings_date", "")) if isinstance(first, dict) else ""
        count = len(events)
        sentences.append(
            f"{name} has {count} upcoming earnings event{'s' if count != 1 else ''}"
            + (f" on {date}" if date else "")
            + "."
        )
    else:
        sentences.append(f"{name} has no scheduled earnings events in the calendar.")

    snapshot = payload.get("sentiment_snapshot")
    if isinstance(snapshot, dict):
        coverage = snapshot.get("coverage_count", 0)
        if snapshot.get("low_coverage"):
            sentences.append(
                "There is no recent news coverage — no sentiment signal is "
                "available, and none is invented here."
            )
        else:
            raw_score = snapshot.get("recency_weighted", 0.0)
            score = float(raw_score) if isinstance(raw_score, int | float) else 0.0
            sentences.append(
                f"Recent news sentiment is {_sentiment_word(score)} "
                f"(recency-weighted {score} across {coverage} scored articles)."
            )
            if snapshot.get("risk_flag"):
                sentences.append(
                    "A litigation/regulatory negative was detected in recent "
                    "headlines — historically a source of elevated uncertainty."
                )

    if events:
        sentences.append(
            "Historically, earnings events move prices; the model makes no "
            "prediction about the outcome."
        )

    if not sentences:
        return f"{name} has no short-term data available yet."
    return " ".join(sentences)


def _long_term(payload: dict[str, Any]) -> str:
    """The long-term paragraph: composite + model votes, hedged."""
    name = str(payload.get("name") or payload.get("ticker") or "The company")
    composite = payload.get("composite")
    sentences: list[str] = []

    if isinstance(composite, dict):
        details: list[str] = []
        grade = composite.get("grade")
        if grade:
            details.append(f"grade {grade}")
        rank = composite.get("rank")
        if rank is not None:
            details.append(f"rank {rank}")
        rank_change = composite.get("rank_change")
        if isinstance(rank_change, int) and rank_change != 0:
            direction = "up" if rank_change > 0 else "down"
            places = "place" if abs(rank_change) == 1 else "places"
            details.append(f"{direction} {abs(rank_change)} {places} vs the previous run")
        suffix = f" ({', '.join(details)})" if details else ""
        sentences.append(f"The composite score is {composite.get('score')}{suffix}.")

    votes = payload.get("model_votes") or []
    probabilities = [
        float(vote["probability"])
        for vote in votes
        if isinstance(vote, dict) and isinstance(vote.get("probability"), int | float)
    ]
    if probabilities:
        listed = " and ".join(str(p) for p in probabilities)
        sentences.append(
            f"The ML models estimate a {listed} probability of a 10% or "
            "larger one-year gain. These are model estimates from historical "
            "patterns, not predictions."
        )
    elif isinstance(composite, dict):
        sentences.append("No ML model votes are available for this run.")

    if not sentences:
        return f"{name} has no scoring run available yet — no long-term assessment is possible."

    return " ".join(sentences)


def _strengths(payload: dict[str, Any]) -> list[str]:
    """Strength sentences from standout pillars (≥ 70)."""
    strengths: list[str] = []
    pillars = payload.get("pillars")
    if not isinstance(pillars, dict):
        return strengths
    labels = {
        "ml": "the ML model ranking",
        "value": "the valuation metrics",
        "quality": "the quality metrics (profitability and balance-sheet strength)",
        "graham": "the Graham margin-of-safety estimate",
        "sentiment": "the news sentiment",
        "analysts": "the analyst coverage",
    }
    for pillar in ("quality", "ml", "value", "graham", "sentiment", "analysts"):
        score = pillars.get(pillar)
        if isinstance(score, int | float) and score >= 70:
            strengths.append(
                f"{labels[pillar].capitalize()} score {score} — historically in "
                "the upper range of the universe."
            )
    return strengths


def _risks(payload: dict[str, Any]) -> list[str]:
    """Risk sentences: weak pillars, disagreement, litigation flags."""
    risks: list[str] = []
    pillars = payload.get("pillars")
    if isinstance(pillars, dict):
        if isinstance(pillars.get("graham"), int | float) and pillars["graham"] < 45:
            mos = (
                (payload.get("graham") or {}).get("margin_of_safety")
                if isinstance(payload.get("graham"), dict)
                else None
            )
            if isinstance(mos, int | float):
                risks.append(
                    f"The Graham valuation pillar scores {pillars['graham']} "
                    f"(margin of safety {mos}) — the price sits above the "
                    "model's estimate of intrinsic value, a valuation concern."
                )
            else:
                risks.append(
                    f"The Graham valuation pillar scores {pillars['graham']} — "
                    "a valuation concern relative to the model's estimate."
                )
        if isinstance(pillars.get("quality"), int | float) and pillars["quality"] < 40:
            risks.append(
                f"The quality pillar scores {pillars['quality']} — weaker "
                "profitability/balance-sheet metrics than most of the universe."
            )

    votes = payload.get("model_votes") or []
    probabilities = [
        float(vote["probability"])
        for vote in votes
        if isinstance(vote, dict) and isinstance(vote.get("probability"), int | float)
    ]
    if (
        len(probabilities) >= 2
        and max(probabilities) - min(probabilities) > _DISAGREEMENT_THRESHOLD
    ):
        risks.append(
            "The ML models disagree about this name (probabilities more than "
            f"{_DISAGREEMENT_THRESHOLD} apart) — the conflict is shown, not averaged away."
        )

    snapshot = payload.get("sentiment_snapshot")
    if isinstance(snapshot, dict) and snapshot.get("risk_flag"):
        risks.append(
            "Litigation/regulatory negatives appear in recent news — "
            "historically associated with elevated uncertainty."
        )
    return risks


def build_narrative(payload: dict[str, Any]) -> dict[str, Any]:
    """Build the rule-based narrative for one company.

    Args:
        payload: Structured scoring data (composite, pillars, Graham
            valuation, sentiment snapshot, model votes, earnings events).

    Returns:
        ``{short_term, long_term, strengths, risks, confidence}`` — all
        text hedged and grounded in the payload.

    Raises:
        NarrativeError: When the payload is empty or the built text
            fails the grounding check (a template bug).
    """
    if not payload or not isinstance(payload, dict):
        raise NarrativeError("narrative payload must be a non-empty dict")

    narrative: dict[str, Any] = {
        "short_term": _short_term(payload),
        "long_term": _long_term(payload),
        "strengths": _strengths(payload),
        "risks": _risks(payload),
        "confidence": _confidence_label(
            len(payload.get("pillars") or {}) if isinstance(payload.get("pillars"), dict) else 0
        ),
    }

    # Enforce the hedged-phrasing contract at build time (a template bug
    # is a build failure, not a shipped violation).
    text = " ".join(
        [
            narrative["short_term"],
            narrative["long_term"],
            *narrative["strengths"],
            *narrative["risks"],
        ]
    ).lower()
    for pattern in _BANNED_PATTERNS:
        if pattern in text:
            raise NarrativeError(f"banned phrase {pattern!r} in narrative")

    validate_grounding(
        " ".join(
            [
                narrative["short_term"],
                narrative["long_term"],
                *narrative["strengths"],
                *narrative["risks"],
            ]
        ),
        payload,
    )
    return narrative
