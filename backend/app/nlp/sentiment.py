"""Document sentiment service (P4.1, design §6.4).

FinBERT (`ProsusAI/finbert`) document-level sentiment for news headlines:

- **score** = P(positive) − P(negative) ∈ [−1, +1];
- **label** = argmax class mapped to ``pos``/``neu``/``neg``;
- the transformer pipeline loads **once** per process (lazy singleton);
- inference is batched (one pipeline call per batch).

The classifier is injectable so tests run against a stub (CI never
downloads models); the real model is exercised via the live smoke test
(``RUN_LIVE_NLP=1``) and in production.

Model downloads go through ``huggingface_hub`` with TLS verification always
on. Behind a TLS-intercepting proxy, point the standard CA environment
variables at the corporate bundle (``SSL_CERT_FILE``/``SSL_CERT_DIR`` for the
httpx-based hub client, ``REQUESTS_CA_BUNDLE`` for requests-based versions)
— never disable verification.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)

# The FinBERT model (design §6.4). Version tag stored with every
# news_sentiment row for provenance.
SENTIMENT_MODEL = "ProsusAI/finbert"

# Batch size for pipeline inference (headlines are short; 32 fits
# comfortably in memory and keeps throughput high).
_BATCH_SIZE = 32


class Classifier(Protocol):
    """The FinBERT pipeline protocol (for injection)."""

    def __call__(self, texts: list[str], **kwargs: Any) -> list[list[dict[str, Any]]]:
        """Return per-text class distributions (label, score)."""
        ...


@dataclass(frozen=True)
class SentimentResult:
    """Document sentiment for one headline."""

    score: float  # P(pos) − P(neg), in [−1, +1]
    label: str  # pos | neu | neg
    model_name: str
    model_version: str


def _load_finbert() -> Classifier:
    """Load the FinBERT text-classification pipeline (all class scores)."""
    from typing import cast  # noqa: PLC0415 - lazy import

    from transformers import pipeline  # noqa: PLC0415 - lazy import

    logger.info("finbert_loading", model=SENTIMENT_MODEL)
    return cast(Classifier, pipeline("text-classification", model=SENTIMENT_MODEL, top_k=None))


class SentimentService:
    """FinBERT document sentiment with a lazy singleton pipeline."""

    def __init__(self, classifier: Classifier | None = None) -> None:
        """Wire a classifier (injected) or prepare the lazy loader."""
        self._injected = classifier
        self._cached: Classifier | None = None
        self._lock = threading.Lock()

    def _classifier(self) -> Classifier:
        """The pipeline, loaded once per process (thread-safe)."""
        if self._injected is not None:
            return self._injected
        if self._cached is None:
            with self._lock:
                if self._cached is None:
                    self._cached = _load_finbert()
        return self._cached

    def score(self, texts: list[str]) -> list[SentimentResult]:
        """Score a batch of headlines.

        Args:
            texts: Headlines (or headline + summary) to score.

        Returns:
            One :class:`SentimentResult` per text, in input order; an
            empty batch returns an empty list without touching the model.
        """
        if not texts:
            return []
        classifier = self._classifier()
        raw = classifier(texts, batch_size=_BATCH_SIZE)
        results: list[SentimentResult] = []
        for distribution in raw:
            scores = {entry["label"]: float(entry["score"]) for entry in distribution}
            p_pos = scores.get("positive", 0.0)
            p_neg = scores.get("negative", 0.0)
            argmax = max(scores, key=lambda label: scores[label])
            results.append(
                SentimentResult(
                    score=round(p_pos - p_neg, 4),
                    label=_map_label(argmax),
                    model_name="finbert",
                    model_version=SENTIMENT_MODEL,
                )
            )
        return results


def _map_label(argmax: str) -> str:
    """Map FinBERT's class names to the design's pos/neu/neg."""
    return {
        "positive": "pos",
        "neutral": "neu",
        "negative": "neg",
    }.get(argmax, "neu")


def score_documents(
    texts: list[str],
    *,
    classifier: Classifier | None = None,
) -> list[SentimentResult]:
    """Module-level convenience: score texts with a (default) service."""
    return SentimentService(classifier=classifier).score(texts)
