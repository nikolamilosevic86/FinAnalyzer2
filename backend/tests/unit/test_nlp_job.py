"""Sentiment scoring job tests (design §5.3 job 5).

The scheduler-facing wrapper around :func:`app.nlp.worker.score_pending_news`:
bounded items per run, a JSON-able result dict, and a clear error (never a
raise) when the NLP runtime is not installed.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.db.models import Company, NewsItem, NewsSentiment
from app.nlp.absa import AspectScore
from app.nlp.job import MAX_ITEMS_PER_RUN, sentiment_scoring_job
from app.nlp.sentiment import SentimentResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class FakeSentiment:
    """Fixed-score sentiment service."""

    def __init__(self) -> None:
        self.scored: list[str] = []

    def score(self, texts: list[str]) -> list[SentimentResult]:
        self.scored.extend(texts)
        return [
            SentimentResult(
                score=0.3, label="pos", model_name="finbert", model_version="ProsusAI/finbert"
            )
            for _ in texts
        ]


class FakeAspects:
    """One-aspect ABSA service."""

    def __init__(self) -> None:
        self.calls = 0

    def score_aspects(self, text: str, *, headline_sentiment: float) -> list[AspectScore]:
        self.calls += 1
        return [AspectScore(aspect="Earnings", polarity=headline_sentiment, relevance=0.8)]


async def _seed(session: AsyncSession, count: int) -> None:
    now = datetime.now(tz=UTC)
    session.add(Company(ticker="AAPL", name="Apple", currency="USD"))
    for i in range(count):
        session.add(
            NewsItem(
                news_id=f"AAPL-{i:04d}",
                ticker="AAPL",
                published_at=now - timedelta(minutes=i),
                title=f"Apple headline {i}",
                url=f"https://example.com/{i}",
                source="yahoo_news",
                hash=f"h-{i}",
            )
        )
    await session.commit()


async def test_job_scores_pending_items(db_session: AsyncSession) -> None:
    """Pending news is scored and the result dict reports the counts."""
    await _seed(db_session, 3)
    sentiment = FakeSentiment()

    result = await sentiment_scoring_job(
        db_session, sentiment_service=sentiment, aspect_service=FakeAspects(), absa_enabled=True
    )

    assert result == {"scored": 3, "failed": 0, "error": None}
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert len(rows) == 3


async def test_job_respects_max_items_per_run(db_session: AsyncSession) -> None:
    """One run scores at most ``max_items``; the remainder stays pending."""
    await _seed(db_session, 7)

    result = await sentiment_scoring_job(
        db_session, sentiment_service=FakeSentiment(), aspect_service=FakeAspects(), max_items=4
    )

    assert result["scored"] == 4
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert len(rows) == 4


def test_default_max_items_per_run_is_bounded() -> None:
    """The default per-run cap is a positive, bounded constant."""
    assert 0 < MAX_ITEMS_PER_RUN <= 1000


async def test_job_without_transformers_returns_error(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing ``transformers`` yields an error dict instead of raising."""
    await _seed(db_session, 2)
    monkeypatch.setitem(sys.modules, "transformers", None)

    result = await sentiment_scoring_job(db_session)

    assert result["scored"] == 0
    assert result["failed"] == 0
    assert isinstance(result["error"], str)
    assert "transformers" in result["error"]
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert rows == []


async def test_job_with_absa_disabled_stores_empty_aspects(db_session: AsyncSession) -> None:
    """With ABSA disabled the aspect model is never called; aspects are empty."""
    await _seed(db_session, 2)
    aspects = FakeAspects()

    result = await sentiment_scoring_job(
        db_session, sentiment_service=FakeSentiment(), aspect_service=aspects, absa_enabled=False
    )

    assert result["scored"] == 2
    assert aspects.calls == 0
    rows = (await db_session.execute(select(NewsSentiment))).scalars().all()
    assert all(row.aspects_json == {"aspects": []} for row in rows)


async def test_job_reports_model_failure_without_raising(db_session: AsyncSession) -> None:
    """A model failure is reported in the result dict (the scheduler records it)."""
    await _seed(db_session, 2)

    class Exploding(FakeSentiment):
        def score(self, texts: list[str]) -> list[Any]:
            raise RuntimeError("model load failed")

    result = await sentiment_scoring_job(
        db_session, sentiment_service=Exploding(), aspect_service=FakeAspects()
    )

    assert result == {"scored": 0, "failed": 2, "error": "model load failed"}
