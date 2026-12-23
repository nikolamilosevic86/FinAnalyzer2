"""Scheduler entry point for the news sentiment worker (design §5.3 job 5).

Wraps :func:`app.nlp.worker.score_pending_news` for the job scheduler:

- one run scores at most :data:`MAX_ITEMS_PER_RUN` items, so a large
  backfill on CPU spreads across runs instead of one unbounded job;
- the result is a JSON-able dict (``scored``/``failed``/``error``) that the
  scheduler records as the run detail;
- when the optional NLP runtime (``transformers``) is not installed, the
  job returns an error dict instead of raising, and nothing is marked failed.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.nlp.absa import AspectService, is_absa_enabled
from app.nlp.sentiment import SentimentService
from app.nlp.worker import score_pending_news

logger = get_logger(__name__)

# Upper bound on news items scored per job run (CPU-bound FinBERT/NLI work).
MAX_ITEMS_PER_RUN = 500
_NLP_RUNTIME_MODULE = "transformers"
_MISSING_RUNTIME_ERROR = (
    "NLP runtime unavailable: the 'transformers' package is not installed "
    "(install transformers + torch to enable sentiment scoring)"
)


def _nlp_runtime_available() -> bool:
    """Whether ``transformers`` can be imported (without importing it)."""
    try:
        return importlib.util.find_spec(_NLP_RUNTIME_MODULE) is not None
    except (ImportError, ValueError):
        return False


async def sentiment_scoring_job(
    session: AsyncSession,
    *,
    sentiment_service: SentimentService | Any | None = None,
    aspect_service: AspectService | Any | None = None,
    max_items: int = MAX_ITEMS_PER_RUN,
    absa_enabled: bool | None = None,
) -> dict[str, Any]:
    """Score up to ``max_items`` pending news items.

    Args:
        session: Active async database session.
        sentiment_service: Optional injected document-sentiment service
            (defaults to FinBERT, loaded lazily in a worker thread).
        aspect_service: Optional injected aspect service (defaults to the
            zero-shot NLI service).
        max_items: Cap on items scored this run (default
            :data:`MAX_ITEMS_PER_RUN`); the rest stays pending.
        absa_enabled: Whether to run aspect scoring; ``None`` reads the
            ``ABSA_ENABLED`` environment flag (default on).

    Returns:
        ``{"scored": int, "failed": int, "error": str | None}``. A missing
        NLP runtime or a model failure is reported in ``error`` — the job
        never raises for those, so the scheduler records the outcome.
    """
    run_absa = is_absa_enabled() if absa_enabled is None else absa_enabled
    needs_runtime = sentiment_service is None or (run_absa and aspect_service is None)
    if needs_runtime and not _nlp_runtime_available():
        logger.error("sentiment_job_runtime_missing", module=_NLP_RUNTIME_MODULE)
        return {"scored": 0, "failed": 0, "error": _MISSING_RUNTIME_ERROR}

    result = await score_pending_news(
        session,
        sentiment_service=sentiment_service,
        aspect_service=aspect_service,
        max_items=max_items,
        absa_enabled=run_absa,
    )
    return {"scored": result.scored, "failed": result.failed, "error": result.error}
