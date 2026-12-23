"""Sentiment scoring worker tests (P4.3, design §5.3 job 5, §6.4).

The worker consumes unscored news items (the queue = ``news_item`` rows
without a ``news_sentiment`` row), scores them with the sentiment +
aspect services, and persists ``news_sentiment`` rows with model
provenance.

- New news is enqueued (found) and scored.
- Scored rows carry model name + version.
- A deduped cluster is scored once (only stored representatives exist —
  the P1.3 dedup guarantees the queue holds one row per story).
- The worker survives a model-load failure (items stay unscored, the
  error is logged, the run reports the failure — no crash, no partial
  rows).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.db.models import Company, NewsItem, NewsSentiment
from app.nlp.worker import WorkerResult, score_pending_news
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class StubSentiment:
    """A stub sentiment service returning a fixed result per text."""

    def __init__(self, score: float = 0.5) -> None:
        self.fixed_score = score
        self.scored: list[str] = []

    def score(self, texts: list[str]) -> list[Any]:
        self.scored.extend(texts)
        from app.nlp.sentiment import SentimentResult

        return [
            SentimentResult(
                score=self.fixed_score,
                label="pos" if self.fixed_score > 0 else "neg",
                model_name="finbert",
                model_version="ProsusAI/finbert",
            )
            for _ in texts
        ]


class StubAspects:
    """A stub aspect service returning one aspect per headline."""

    def score_aspects(self, text: str, *, headline_sentiment: float) -> list[Any]:
        from app.nlp.absa import AspectScore

        return [AspectScore(aspect="Earnings", polarity=headline_sentiment, relevance=0.9)]


class ExplodingSentiment(StubSentiment):
    """A sentiment service whose model fails to load / score."""

    def score(self, texts: list[str]) -> list[Any]:
        raise RuntimeError("model load failed: out of memory")


async def _seed_news(session: AsyncSession, tickers: list[str], per_ticker: int = 2) -> list[str]:
    """Seed companies + news items; returns the news_ids."""
    now = datetime.now(tz=UTC)
    news_ids: list[str] = []
    for ticker in tickers:
        session.add(Company(ticker=ticker, name=ticker, currency="USD"))
        for i in range(per_ticker):
            news_id = f"{ticker}-{i:04d}"
            session.add(
                NewsItem(
                    news_id=news_id,
                    ticker=ticker,
                    published_at=now - timedelta(hours=i),
                    title=f"{ticker} headline {i}",
                    url=f"https://example.com/{ticker}/{i}",
                    source="finnhub",
                    hash=f"hash-{ticker}-{i}",
                )
            )
            news_ids.append(news_id)
    await session.commit()
    return news_ids


# ---------------------------------------------------------------------------
# Scoring + persistence
# ---------------------------------------------------------------------------


async def test_new_news_enqueued_and_scored(db_session: AsyncSession) -> None:
    """Unscored news items are found and scored."""
    news_ids = await _seed_news(db_session, ["AAPL"])
    sentiment = StubSentiment(score=0.6)
    result = await score_pending_news(
        db_session,
        sentiment_service=sentiment,
        aspect_service=StubAspects(),
    )
    assert result.scored == len(news_ids)
    assert len(sentiment.scored) == len(news_ids)


async def test_scored_rows_written_with_model_version(db_session: AsyncSession) -> None:
    """Persisted rows carry doc score, label, aspects, and model provenance."""
    await _seed_news(db_session, ["MSFT"])
    await score_pending_news(
        db_session,
        sentiment_service=StubSentiment(score=0.6),
        aspect_service=StubAspects(),
    )
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert len(rows) == 2
    for row in rows:
        assert row.doc_score == Decimal("0.6000")
        assert row.doc_label == "pos"
        assert row.aspects_json is not None
        assert row.aspects_json["aspects"][0]["aspect"] == "Earnings"
        assert row.model_name == "finbert"
        assert row.model_version == "ProsusAI/finbert"
        assert row.scored_at is not None


async def test_already_scored_news_not_rescored(db_session: AsyncSession) -> None:
    """Items with an existing news_sentiment row are skipped (idempotent)."""
    await _seed_news(db_session, ["TSLA"])
    sentiment = StubSentiment()
    await score_pending_news(
        db_session,
        sentiment_service=sentiment,
        aspect_service=StubAspects(),
    )
    first_count = len(sentiment.scored)
    assert first_count == 2

    # Re-run: nothing new to score.
    result = await score_pending_news(
        db_session,
        sentiment_service=sentiment,
        aspect_service=StubAspects(),
    )
    assert result.scored == 0
    assert len(sentiment.scored) == first_count


async def test_deduped_cluster_scored_once(db_session: AsyncSession) -> None:
    """A deduped cluster contributes one queue item (one representative).

    The P1.3 dedup stores only one row per story cluster, so the queue
    naturally holds one item per story — this test pins that the worker
    scores exactly the stored rows (no re-expansion of clusters).
    """
    await _seed_news(db_session, ["AAPL"], per_ticker=3)
    sentiment = StubSentiment()
    result = await score_pending_news(
        db_session,
        sentiment_service=sentiment,
        aspect_service=StubAspects(),
    )
    # 3 stored rows → 3 scored texts (one per representative).
    assert result.scored == 3
    assert len(sentiment.scored) == 3


async def test_worker_survives_model_load_failure(db_session: AsyncSession) -> None:
    """A model failure leaves items unscored and reports the failure."""
    await _seed_news(db_session, ["NVDA"])
    result = await score_pending_news(
        db_session,
        sentiment_service=ExplodingSentiment(),
        aspect_service=StubAspects(),
    )
    assert result.scored == 0
    assert result.failed == 2
    assert result.error is not None
    # No partial rows were written.
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert rows == []


async def test_worker_recovers_after_failure(db_session: AsyncSession) -> None:
    """After a failure, a later run with a working model scores the items."""
    await _seed_news(db_session, ["AMD"])
    await score_pending_news(
        db_session,
        sentiment_service=ExplodingSentiment(),
        aspect_service=StubAspects(),
    )
    result = await score_pending_news(
        db_session,
        sentiment_service=StubSentiment(score=0.4),
        aspect_service=StubAspects(),
    )
    assert result.scored == 2
    assert result.failed == 0


async def test_empty_queue_is_noop(db_session: AsyncSession) -> None:
    """No unscored news → a zero-scored result, no model calls."""
    sentiment = StubSentiment()
    result = await score_pending_news(
        db_session,
        sentiment_service=sentiment,
        aspect_service=StubAspects(),
    )
    assert result.scored == 0
    assert sentiment.scored == []


async def test_batch_scoring_respects_batch_size(db_session: AsyncSession) -> None:
    """Large queues are scored in batches (bounded memory)."""
    await _seed_news(db_session, ["A", "B", "C"], per_ticker=4)
    scored_batches: list[int] = []

    class CountingSentiment(StubSentiment):
        def score(self, texts: list[str]) -> list[Any]:
            scored_batches.append(len(texts))
            return super().score(texts)

    await score_pending_news(
        db_session,
        sentiment_service=CountingSentiment(),
        aspect_service=StubAspects(),
        batch_size=5,
    )
    assert sum(scored_batches) == 12
    assert all(size <= 5 for size in scored_batches)


async def test_result_shape(db_session: AsyncSession) -> None:
    """WorkerResult carries scored/failed counts and an optional error."""
    result = WorkerResult(scored=3, failed=1, error="boom")
    assert result.scored == 3
    assert result.failed == 1
    assert result.error == "boom"


# ---------------------------------------------------------------------------
# Off-loop inference, ABSA toggle, per-run cap
# ---------------------------------------------------------------------------


async def test_model_calls_run_off_the_event_loop_thread(db_session: AsyncSession) -> None:
    """Classifier calls run in a worker thread so they never block the loop."""
    import threading

    await _seed_news(db_session, ["AAPL"], per_ticker=1)
    loop_thread = threading.get_ident()
    threads: list[int] = []

    class ThreadRecordingSentiment(StubSentiment):
        def score(self, texts: list[str]) -> list[Any]:
            threads.append(threading.get_ident())
            return super().score(texts)

    class ThreadRecordingAspects(StubAspects):
        def score_aspects(self, text: str, *, headline_sentiment: float) -> list[Any]:
            threads.append(threading.get_ident())
            return super().score_aspects(text, headline_sentiment=headline_sentiment)

    await score_pending_news(
        db_session,
        sentiment_service=ThreadRecordingSentiment(),
        aspect_service=ThreadRecordingAspects(),
    )
    assert len(threads) == 2
    assert loop_thread not in threads


async def test_absa_disabled_stores_empty_aspects(db_session: AsyncSession) -> None:
    """With ABSA disabled, rows store an empty aspect list and ABSA is never called."""
    await _seed_news(db_session, ["AAPL"])

    class FailingAspects(StubAspects):
        def score_aspects(self, text: str, *, headline_sentiment: float) -> list[Any]:
            raise AssertionError("ABSA must not run when disabled")

    result = await score_pending_news(
        db_session,
        sentiment_service=StubSentiment(),
        aspect_service=FailingAspects(),
        absa_enabled=False,
    )
    assert result.scored == 2
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert [row.aspects_json for row in rows] == [{"aspects": []}, {"aspects": []}]


async def test_absa_enabled_flag_defaults_from_env(
    db_session: AsyncSession, monkeypatch: Any
) -> None:
    """``ABSA_ENABLED=false`` in the environment disables ABSA by default."""
    monkeypatch.setenv("ABSA_ENABLED", "false")
    await _seed_news(db_session, ["AAPL"], per_ticker=1)

    class FailingAspects(StubAspects):
        def score_aspects(self, text: str, *, headline_sentiment: float) -> list[Any]:
            raise AssertionError("ABSA must not run when disabled")

    result = await score_pending_news(
        db_session, sentiment_service=StubSentiment(), aspect_service=FailingAspects()
    )
    assert result.scored == 1


async def test_aspect_failure_leaves_items_unscored(db_session: AsyncSession) -> None:
    """An ABSA model failure is isolated like a sentiment failure (no partial rows)."""
    await _seed_news(db_session, ["AAPL"])

    class ExplodingAspects(StubAspects):
        def score_aspects(self, text: str, *, headline_sentiment: float) -> list[Any]:
            raise RuntimeError("nli model failed")

    result = await score_pending_news(
        db_session,
        sentiment_service=StubSentiment(),
        aspect_service=ExplodingAspects(),
        absa_enabled=True,
    )
    assert result.scored == 0
    assert result.failed == 2
    assert result.error == "nli model failed"
    assert (await db_session.execute(select(NewsSentiment))).scalars().all() == []


async def test_max_items_caps_one_pass(db_session: AsyncSession) -> None:
    """``max_items`` bounds how many items one pass scores; the rest stay pending."""
    await _seed_news(db_session, ["A", "B"], per_ticker=4)
    sentiment = StubSentiment()
    result = await score_pending_news(
        db_session,
        sentiment_service=sentiment,
        aspect_service=StubAspects(),
        batch_size=3,
        max_items=5,
    )
    assert result.scored == 5
    assert len(sentiment.scored) == 5
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert len(rows) == 5
