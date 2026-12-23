"""Aspect-based sentiment tests (P4.2, design §6.4).

Zero-shot NLI (`facebook/bart-large-mnli`) over the fixed 9-aspect
financial taxonomy, behind the swap-friendly ``score_aspects()``
interface (design §8.3):

- aspects come only from the fixed taxonomy;
- each detected aspect carries a polarity in [−1, +1];
- the NLI hypothesis mapping is documented and testable;
- a headline with no aspect above threshold returns an empty list —
  not an error.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.nlp.absa import (
    ASPECT_TAXONOMY,
    ASPECT_THRESHOLD,
    AspectScore,
    AspectService,
    score_aspects,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class StubZeroShot:
    """A stub zero-shot pipeline returning fixed label scores."""

    def __init__(self, mapping: dict[str, dict[str, float]] | None = None) -> None:
        self._mapping = mapping or {}
        self.calls: list[str] = []

    def __call__(self, text: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(text)
        scores = self._mapping.get(
            text,
            dict.fromkeys(ASPECT_TAXONOMY, 0.1),
        )
        labels = sorted(scores, key=lambda label: -scores[label])
        return {
            "sequence": text,
            "labels": labels,
            "scores": [scores[label] for label in labels],
        }


def _service(mapping: dict[str, dict[str, float]] | None = None) -> AspectService:
    """An aspect service wired to a stub pipeline."""
    return AspectService(pipeline=StubZeroShot(mapping))


# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------


def test_aspects_from_fixed_taxonomy() -> None:
    """The taxonomy is exactly the design §6.4 nine aspects."""
    assert set(ASPECT_TAXONOMY) == {
        "Earnings",
        "Guidance",
        "Product",
        "Litigation/Regulatory",
        "M&A",
        "Management",
        "Macro",
        "Supply chain",
        "Analyst action",
    }
    assert len(ASPECT_TAXONOMY) == 9


# ---------------------------------------------------------------------------
# Aspect detection + polarity
# ---------------------------------------------------------------------------


def test_aspect_polarity_in_minus1_1() -> None:
    """Every aspect polarity is bounded to [−1, +1]."""
    service = _service(
        {
            "probe": {
                "Litigation/Regulatory": 0.9,
                "Earnings": 0.1,
                **dict.fromkeys(
                    (a for a in ASPECT_TAXONOMY if a not in ("Litigation/Regulatory", "Earnings")),
                    0.05,
                ),
            }
        }
    )
    results = service.score_aspects("probe", headline_sentiment=-0.6)
    for aspect in results:
        assert -1.0 <= aspect.polarity <= 1.0


def test_zero_shot_nli_hypothesis_mapping() -> None:
    """Aspects are detected via the documented NLI hypothesis template."""
    from app.nlp.absa import _hypothesis_for

    # The hypothesis template turns the aspect label into an NLI premise
    # check — deterministic and testable.
    assert "litigation" in _hypothesis_for("Litigation/Regulatory").lower()
    assert "earnings" in _hypothesis_for("Earnings").lower()
    assert _hypothesis_for("Earnings") != _hypothesis_for("M&A")


def test_earnings_beat_scores_earnings_aspect() -> None:
    """An earnings-beat headline detects the Earnings aspect (positive)."""
    service = _service(
        {
            "Apple beats earnings expectations with record revenue": {
                "Earnings": 0.85,
                "Product": 0.4,
                **{a: 0.05 for a in ASPECT_TAXONOMY if a not in ("Earnings", "Product")},
            }
        }
    )
    results = service.score_aspects(
        "Apple beats earnings expectations with record revenue", headline_sentiment=0.7
    )
    detected = {a.aspect: a for a in results}
    assert "Earnings" in detected
    assert detected["Earnings"].polarity > 0  # positive headline → positive aspect


def test_doj_probe_scores_litigation_negative() -> None:
    """A DOJ-probe headline detects Litigation/Regulatory with negative polarity."""
    service = _service(
        {
            "DOJ opens antitrust probe into App Store practices": {
                "Litigation/Regulatory": 0.9,
                **{a: 0.05 for a in ASPECT_TAXONOMY if a != "Litigation/Regulatory"},
            }
        }
    )
    results = service.score_aspects(
        "DOJ opens antitrust probe into App Store practices", headline_sentiment=-0.7
    )
    detected = {a.aspect: a for a in results}
    assert "Litigation/Regulatory" in detected
    assert detected["Litigation/Regulatory"].polarity < 0


def test_aspect_polarity_follows_headline_sentiment() -> None:
    """Aspect polarity = headline sentiment scaled by aspect relevance."""
    service = _service(
        {"headline": {"Earnings": 0.9, **{a: 0.05 for a in ASPECT_TAXONOMY if a != "Earnings"}}}
    )
    positive = service.score_aspects("headline", headline_sentiment=0.8)
    negative = service.score_aspects("headline", headline_sentiment=-0.8)
    earnings_pos = next(a for a in positive if a.aspect == "Earnings")
    earnings_neg = next(a for a in negative if a.aspect == "Earnings")
    assert earnings_pos.polarity > 0 > earnings_neg.polarity
    assert earnings_pos.polarity == pytest.approx(-earnings_neg.polarity)


def test_below_threshold_aspects_excluded() -> None:
    """Aspects below the relevance threshold are not reported."""
    service = _service(
        {
            "weak": dict.fromkeys(ASPECT_TAXONOMY, 0.2)  # all below 0.5
        }
    )
    results = service.score_aspects("weak", headline_sentiment=0.5)
    assert results == []


# ---------------------------------------------------------------------------
# Empty / edge cases
# ---------------------------------------------------------------------------


def test_no_aspect_returns_empty_not_error() -> None:
    """No aspect above threshold → empty list, not an error."""
    service = _service()
    assert service.score_aspects("unrelated text", headline_sentiment=0.0) == []


def test_empty_text_returns_empty() -> None:
    """An empty headline returns no aspects without calling the pipeline."""
    stub = StubZeroShot()
    service = AspectService(pipeline=stub)
    assert service.score_aspects("", headline_sentiment=0.0) == []
    assert stub.calls == []


def test_aspect_score_shape() -> None:
    """AspectScore carries aspect, polarity, and relevance."""
    score = AspectScore(aspect="Earnings", polarity=0.5, relevance=0.9)
    assert score.aspect == "Earnings"
    assert score.polarity == 0.5
    assert score.relevance == 0.9


def test_threshold_documented() -> None:
    """The relevance threshold is exported (UI copy + tests)."""
    assert 0.0 < ASPECT_THRESHOLD < 1.0


def test_score_aspects_convenience() -> None:
    """The module-level convenience function scores one headline."""
    results = score_aspects(
        "headline",
        headline_sentiment=0.5,
        pipeline=StubZeroShot(
            {"headline": {"Earnings": 0.9, **{a: 0.05 for a in ASPECT_TAXONOMY if a != "Earnings"}}}
        ),
    )
    assert len(results) == 1
    assert results[0].aspect == "Earnings"


# ---------------------------------------------------------------------------
# Headline-only cap + enable flag
# ---------------------------------------------------------------------------


def test_long_text_truncated_to_headline_length() -> None:
    """ABSA only ever sees headline-length text (bounded CPU cost per call)."""
    from app.nlp.absa import ABSA_MAX_TEXT_CHARS

    stub = StubZeroShot()
    AspectService(pipeline=stub).score_aspects("x" * 10_000, headline_sentiment=0.0)
    assert len(stub.calls[0]) == ABSA_MAX_TEXT_CHARS


def test_absa_enabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """ABSA is on unless ``ABSA_ENABLED`` turns it off."""
    from app.nlp.absa import is_absa_enabled

    monkeypatch.delenv("ABSA_ENABLED", raising=False)
    assert is_absa_enabled() is True


@pytest.mark.parametrize("raw", ["false", "0", "no", "off"])
def test_absa_disabled_via_env(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """``ABSA_ENABLED=false`` (or 0/no/off) disables ABSA."""
    from app.nlp.absa import is_absa_enabled

    monkeypatch.setenv("ABSA_ENABLED", raw)
    assert is_absa_enabled() is False
