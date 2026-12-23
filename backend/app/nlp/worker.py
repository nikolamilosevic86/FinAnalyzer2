"""Sentiment scoring worker (P4.3, design §5.3 job 5, §6.4).

A continuous worker that consumes the news queue — ``news_item`` rows
without a ``news_sentiment`` row — and persists document sentiment +
aspect scores with model provenance.

- **Queue = unscored news**: the P1.3 dedup stores one row per story
  cluster, so scoring each stored row scores each story exactly once.
- **Idempotent**: items with an existing ``news_sentiment`` row are
  never re-scored; backfilled news (P1.3) flows through the same path.
- **Failure isolation**: a model-load or inference failure leaves the
  items unscored (no partial rows), logs the error, and reports it on
  the result — the next run picks the items back up.
- **Batched**: large queues are scored in bounded batches; ``max_items``
  optionally caps one pass so a large backfill spreads across runs.
- **Off-loop inference**: model loading and inference are synchronous CPU
  work, so every classifier call runs in a worker thread
  (:func:`asyncio.to_thread`) and never blocks the event loop.
- **ABSA toggle**: zero-shot ABSA is slow on CPU (nine NLI passes per
  headline); it can be disabled via ``ABSA_ENABLED=false``, in which case
  rows store an empty aspect list.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import NewsItem, NewsSentiment
from app.nlp.absa import AspectService, is_absa_enabled
from app.nlp.sentiment import SentimentService

logger = get_logger(__name__)

# Default scoring batch size (bounded memory for large backfills).
_DEFAULT_BATCH_SIZE = 64


@dataclass(frozen=True)
class WorkerResult:
    """Outcome of one worker pass."""

    scored: int
    failed: int
    error: str | None = None


async def _pending_news_ids(session: AsyncSession, limit: int) -> list[tuple[str, str, str]]:
    """Unscored news rows: (news_id, ticker, title).

    Left-anti-join against ``news_sentiment`` — the queue is exactly the
    rows without a score, in publication order (oldest first so the
    backfill progresses chronologically).
    """
    rows = (
        await session.execute(
            select(NewsItem.news_id, NewsItem.ticker, NewsItem.title)
            .outerjoin(NewsSentiment, NewsItem.news_id == NewsSentiment.news_id)
            .where(NewsSentiment.id.is_(None))
            .order_by(NewsItem.published_at.asc())
            .limit(limit)
        )
    ).all()
    return [(row[0], row[1], row[2]) for row in rows]


def _score_all_aspects(aspects: Any, titles: list[str], sentiments: list[Any]) -> list[list[Any]]:
    """Run ABSA for every headline of a batch (blocking; call in a thread)."""
    return [
        aspects.score_aspects(title, headline_sentiment=result.score)
        for title, result in zip(titles, sentiments, strict=True)
    ]


def _aspects_payload(aspects: list[Any]) -> dict[str, Any]:
    """Serialize aspect scores into the ``aspects_json`` payload."""
    return {
        "aspects": [
            {"aspect": a.aspect, "polarity": a.polarity, "relevance": a.relevance} for a in aspects
        ]
    }


async def score_pending_news(
    session: AsyncSession,
    *,
    sentiment_service: SentimentService | Any | None = None,
    aspect_service: AspectService | Any | None = None,
    batch_size: int = _DEFAULT_BATCH_SIZE,
    max_items: int | None = None,
    absa_enabled: bool | None = None,
) -> WorkerResult:
    """Score pending news items in one pass.

    Args:
        session: Active async database session.
        sentiment_service: The document-sentiment service (defaults to
            the real FinBERT service).
        aspect_service: The aspect service (defaults to the real
            zero-shot NLI service; never built when ABSA is disabled).
        batch_size: How many items to score per model call.
        max_items: Optional cap on items scored in this pass (``None`` =
            drain the queue); the remainder stays pending for the next run.
        absa_enabled: Whether to run aspect scoring; ``None`` reads the
            ``ABSA_ENABLED`` environment flag (default on). When off, rows
            store ``{"aspects": []}``.

    Returns:
        A :class:`WorkerResult`. On model failure the failing batch (and
        everything after it) remains unscored: ``scored`` counts only the
        batches committed before the failure, ``failed`` counts the items
        in the failing batch, and ``error`` carries the reason. The items
        stay pending and are retried on the next run.
    """
    run_absa = is_absa_enabled() if absa_enabled is None else absa_enabled
    sentiment = sentiment_service if sentiment_service is not None else SentimentService()
    aspects: Any = None
    if run_absa:
        aspects = aspect_service if aspect_service is not None else AspectService()

    total_scored = 0
    while max_items is None or total_scored < max_items:
        limit = batch_size if max_items is None else min(batch_size, max_items - total_scored)
        pending = await _pending_news_ids(session, limit=limit)
        if not pending:
            break

        titles = [title for _, _, title in pending]
        try:
            sentiments = await asyncio.to_thread(sentiment.score, titles)
            aspect_lists: list[list[Any]] = (
                await asyncio.to_thread(_score_all_aspects, aspects, titles, sentiments)
                if aspects is not None
                else [[] for _ in titles]
            )
        except Exception as exc:  # noqa: BLE001 - the worker must survive any model failure
            logger.error("sentiment_worker_model_failure", error=str(exc))
            return WorkerResult(scored=total_scored, failed=len(pending), error=str(exc))

        scored_at = datetime.now(tz=UTC)
        rows: list[NewsSentiment] = []
        for (news_id, _ticker, _title), sentiment_result, aspect_scores in zip(
            pending, sentiments, aspect_lists, strict=True
        ):
            rows.append(
                NewsSentiment(
                    news_id=news_id,
                    doc_score=Decimal(str(round(sentiment_result.score, 4))),
                    doc_label=sentiment_result.label,
                    aspects_json=_aspects_payload(aspect_scores),
                    model_name=sentiment_result.model_name,
                    model_version=sentiment_result.model_version,
                    scored_at=scored_at,
                )
            )

        session.add_all(rows)
        await session.commit()
        total_scored += len(rows)
        logger.info("sentiment_worker_batch_scored", batch=len(rows))

    if total_scored == 0:
        return WorkerResult(scored=0, failed=0)
    logger.info("sentiment_worker_scored", scored=total_scored, batch_size=batch_size)
    return WorkerResult(scored=total_scored, failed=0)
