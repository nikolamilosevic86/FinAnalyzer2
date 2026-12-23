"""Aspect-based sentiment (P4.2, design §6.4).

Zero-shot NLI (`facebook/bart-large-mnli`) over the fixed 9-aspect
financial taxonomy. Each headline is checked against one hypothesis per
aspect ("This headline is about {aspect}."); aspects whose relevance
score clears the threshold are reported with a polarity derived from the
headline's document sentiment scaled by relevance — the aspect says
*what* the news is about, the document classifier says *whether it is
good or bad*.

The pipeline is injectable behind :meth:`AspectService.score_aspects`
(swap-friendly per design §8.3 — a trained ABSA model can replace the
zero-shot NLI without touching callers).
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)

# The zero-shot NLI model (design §6.4).
ABSA_MODEL = "facebook/bart-large-mnli"

# The fixed financial taxonomy (design §6.4) — exactly nine aspects.
ASPECT_TAXONOMY: tuple[str, ...] = (
    "Earnings",
    "Guidance",
    "Product",
    "Litigation/Regulatory",
    "M&A",
    "Management",
    "Macro",
    "Supply chain",
    "Analyst action",
)

# Relevance threshold: an aspect must score at least this NLI confidence
# to be reported (below that the aspect attribution is noise).
ASPECT_THRESHOLD = 0.5

# ABSA runs one NLI pass per aspect (nine per text) on CPU, so it is capped
# to headline-length input: longer text (summaries/bodies) is truncated.
ABSA_MAX_TEXT_CHARS = 300

# Environment flag that turns ABSA off entirely (document sentiment still
# runs; rows store an empty aspect list). Default: enabled.
ABSA_ENABLED_ENV = "ABSA_ENABLED"
_FALSY_FLAG_VALUES = frozenset({"0", "false", "no", "off"})


class ZeroShotPipeline(Protocol):
    """The zero-shot NLI pipeline protocol (for injection)."""

    def __call__(self, text: str, **kwargs: Any) -> dict[str, Any]:
        """Return ``{"labels": [...], "scores": [...]}`` for the text."""
        ...


@dataclass(frozen=True)
class AspectScore:
    """One detected aspect with its polarity and detection confidence."""

    aspect: str
    polarity: float  # in [−1, +1]; headline sentiment scaled by relevance
    relevance: float  # the NLI confidence for this aspect


def is_absa_enabled() -> bool:
    """Whether aspect scoring is enabled (env ``ABSA_ENABLED``, default true).

    Returns:
        ``False`` when ``ABSA_ENABLED`` is ``0``/``false``/``no``/``off``
        (case-insensitive); ``True`` otherwise, including when unset.
    """
    raw = os.environ.get(ABSA_ENABLED_ENV, "")
    return raw.strip().lower() not in _FALSY_FLAG_VALUES


def _hypothesis_for(aspect: str) -> str:
    """The NLI hypothesis template for one aspect.

    The template is the documented mapping between the taxonomy label
    and the NLI premise check — deterministic and testable.
    """
    return f"This headline is about the company's {aspect.lower()}."


def _load_zero_shot() -> ZeroShotPipeline:
    """Load the zero-shot NLI pipeline (multi-label)."""
    from typing import cast  # noqa: PLC0415 - lazy import

    from transformers import pipeline  # noqa: PLC0415 - lazy import

    logger.info("absa_model_loading", model=ABSA_MODEL)
    return cast(ZeroShotPipeline, pipeline("zero-shot-classification", model=ABSA_MODEL))


class AspectService:
    """Zero-shot NLI aspect detection with a lazy singleton pipeline."""

    def __init__(self, pipeline: ZeroShotPipeline | None = None) -> None:
        """Wire a pipeline (injected) or prepare the lazy loader."""
        self._injected = pipeline
        self._cached: ZeroShotPipeline | None = None
        self._lock = threading.Lock()

    def _pipeline(self) -> ZeroShotPipeline:
        """The pipeline, loaded once per process (thread-safe)."""
        if self._injected is not None:
            return self._injected
        if self._cached is None:
            with self._lock:
                if self._cached is None:
                    self._cached = _load_zero_shot()
        return self._cached

    def score_aspects(self, text: str, *, headline_sentiment: float) -> list[AspectScore]:
        """Detect the aspects of one headline with polarities.

        Args:
            text: The headline (empty → no aspects, no pipeline call);
                truncated to :data:`ABSA_MAX_TEXT_CHARS` before inference.
            headline_sentiment: The document sentiment in [−1, +1]
                (from :mod:`app.nlp.sentiment`) — drives the polarity.

        Returns:
            Detected aspects (relevance ≥ threshold), each with polarity
            = headline_sentiment × relevance, in [−1, +1]. An empty list
            when no aspect clears the threshold — never an error.
        """
        if not text:
            return []
        zero_shot = self._pipeline()
        result = zero_shot(
            text[:ABSA_MAX_TEXT_CHARS],
            candidate_labels=list(ASPECT_TAXONOMY),
            multi_label=True,
        )
        aspects: list[AspectScore] = []
        for label, relevance in zip(result["labels"], result["scores"], strict=True):
            if float(relevance) < ASPECT_THRESHOLD:
                continue
            aspects.append(
                AspectScore(
                    aspect=label,
                    polarity=round(headline_sentiment * float(relevance), 4),
                    relevance=round(float(relevance), 4),
                )
            )
        return aspects


def score_aspects(
    text: str,
    *,
    headline_sentiment: float,
    pipeline: ZeroShotPipeline | None = None,
) -> list[AspectScore]:
    """Module-level convenience: score one headline's aspects."""
    return AspectService(pipeline=pipeline).score_aspects(
        text, headline_sentiment=headline_sentiment
    )
