"""Document sentiment service tests (P4.1, design §6.4).

FinBERT (`ProsusAI/finbert`) document sentiment:

- score ∈ [−1, +1] where score = P(pos) − P(neg);
- label mapping pos/neu/neg from the argmax class;
- the model loads once (singleton) — not per call;
- batched inference over many headlines.

The transformer is loaded lazily and can be injected, so tests run
against a stub classifier (no model download in CI); a live smoke test
exercises the real model explicitly.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.nlp.sentiment import (
    SENTIMENT_MODEL,
    SentimentResult,
    SentimentService,
    score_documents,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class StubClassifier:
    """A stub FinBERT pipeline returning fixed class distributions."""

    def __init__(self, mapping: dict[str, dict[str, float]] | None = None) -> None:
        self._mapping = mapping or {}
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str], **kwargs: Any) -> list[list[dict[str, Any]]]:
        self.calls.append(list(texts))
        results: list[list[dict[str, Any]]] = []
        for text in texts:
            dist = self._mapping.get(
                text,
                {"positive": 0.6, "neutral": 0.3, "negative": 0.1},
            )
            results.append([{"label": label, "score": score} for label, score in dist.items()])
        return results


def _service(mapping: dict[str, dict[str, float]] | None = None) -> SentimentService:
    """A service wired to a stub classifier."""
    return SentimentService(classifier=StubClassifier(mapping))


# ---------------------------------------------------------------------------
# Score computation
# ---------------------------------------------------------------------------


def test_score_is_p_pos_minus_p_neg() -> None:
    """score = P(pos) − P(neg) ∈ [−1, +1] (design §6.4)."""
    service = _service(
        {
            "bullish": {"positive": 0.9, "neutral": 0.08, "negative": 0.02},
            "bearish": {"positive": 0.02, "neutral": 0.08, "negative": 0.9},
        }
    )
    results = service.score(["bullish", "bearish"])
    assert results[0].score == pytest.approx(0.88)
    assert results[1].score == pytest.approx(-0.88)


def test_finbert_score_in_minus1_1() -> None:
    """Every score is bounded to [−1, +1] regardless of class scores."""
    service = _service({"extreme": {"positive": 1.0, "neutral": 0.0, "negative": 0.0}})
    results = service.score(["extreme"])
    assert -1.0 <= results[0].score <= 1.0


def test_label_mapping_pos_neu_neg() -> None:
    """The label is the argmax class mapped to pos/neu/neg."""
    service = _service(
        {
            "pos": {"positive": 0.7, "neutral": 0.2, "negative": 0.1},
            "neu": {"positive": 0.1, "neutral": 0.8, "negative": 0.1},
            "neg": {"positive": 0.1, "neutral": 0.2, "negative": 0.7},
        }
    )
    results = service.score(["pos", "neu", "neg"])
    assert [r.label for r in results] == ["pos", "neu", "neg"]


def test_label_thresholds_match_score_sign() -> None:
    """The label agrees with the score's sign convention."""
    service = _service(
        {
            "up": {"positive": 0.8, "neutral": 0.1, "negative": 0.1},
            "down": {"positive": 0.1, "neutral": 0.1, "negative": 0.8},
        }
    )
    results = service.score(["up", "down"])
    assert results[0].score > 0 and results[0].label == "pos"
    assert results[1].score < 0 and results[1].label == "neg"


def test_batched_inference_single_call() -> None:
    """A batch of headlines goes through the pipeline in one call."""
    stub = StubClassifier()
    service = SentimentService(classifier=stub)
    texts = [f"headline {i}" for i in range(10)]
    results = service.score(texts)
    assert len(stub.calls) == 1
    assert stub.calls[0] == texts
    assert len(results) == 10


def test_empty_batch_returns_empty() -> None:
    """No texts → no results, no pipeline call."""
    stub = StubClassifier()
    service = SentimentService(classifier=stub)
    assert service.score([]) == []
    assert stub.calls == []


def test_result_carries_model_version() -> None:
    """Each result records the model name + version (provenance)."""
    service = _service()
    result = service.score(["anything"])[0]
    assert result.model_name == "finbert"
    assert result.model_version == SENTIMENT_MODEL


def test_result_shape() -> None:
    """SentimentResult carries score, label, and provenance."""
    result = SentimentResult(score=0.5, label="pos", model_name="finbert", model_version="v")
    assert result.score == 0.5
    assert result.label == "pos"


# ---------------------------------------------------------------------------
# Singleton model loading
# ---------------------------------------------------------------------------


def test_model_loaded_once_singleton() -> None:
    """The lazy loader caches the pipeline — one load per process."""
    service = SentimentService(classifier=StubClassifier())
    first = service._classifier()
    second = service._classifier()
    assert first is second


def test_score_documents_convenience() -> None:
    """The module-level convenience function scores a list of texts."""
    results = score_documents(["headline"], classifier=StubClassifier())
    assert len(results) == 1
    assert isinstance(results[0], SentimentResult)


# ---------------------------------------------------------------------------
# Live model smoke (explicitly marked; skipped unless RUN_LIVE_NLP=1)
# ---------------------------------------------------------------------------


def test_live_finbert_reference_headlines() -> None:
    """Hand-labeled reference headlines score as expected (live model).

    Skipped unless ``RUN_LIVE_NLP=1`` — CI never downloads models.
    """
    import os

    if os.environ.get("RUN_LIVE_NLP") != "1":
        pytest.skip("live NLP smoke requires RUN_LIVE_NLP=1")

    service = SentimentService()
    headlines = [
        ("Apple beats earnings expectations with record revenue", "pos"),
        ("Shares surge after blowout quarterly results", "pos"),
        ("Company files for bankruptcy protection", "neg"),
        ("Regulators open antitrust probe into App Store", "neg"),
        ("The company will report earnings next Tuesday", "neu"),
    ]
    results = service.score([text for text, _ in headlines])
    correct = sum(
        1
        for result, (_, expected) in zip(results, headlines, strict=True)
        if result.label == expected
    )
    # ≥ 4 of 5 hand-labeled headlines agree (the model is strong but not
    # perfect; the design's acceptance is the fixture set, not 100%).
    assert correct >= 4, f"only {correct}/5 reference headlines matched"
