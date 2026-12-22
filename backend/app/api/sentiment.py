"""Company sentiment endpoints (P4.5, design §7.2).

- ``GET /api/v1/company/{ticker}/news`` — the scored news feed (doc
  sentiment + aspects + provenance), bounded window, newest first.
- ``GET /api/v1/company/{ticker}/sentiment-series`` — daily aggregates
  (mean sentiment + article count) for the sentiment chart.

The window parameter is bounded to the documented values (7/30/90/365
days — working agreement §2: bounded inputs); unknown tickers → 404
with a generic message (no internals leaked).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.db.models import Company, NewsItem, NewsSentiment

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)

# Bounded window values (days); anything else → 422 (§2 bounded inputs).
_ALLOWED_WINDOWS = (7, 30, 90, 365)


class SentimentPayload(BaseModel):
    """Document sentiment + aspects for one news item."""

    score: float = Field(description="Document sentiment in [−1, +1]")
    label: str = Field(description="pos | neu | neg")
    aspects: list[dict[str, Any]] = Field(description="Detected aspects with polarities")
    model_name: str = Field(description="Sentiment model name")
    model_version: str = Field(description="Sentiment model version")


class NewsFeedItem(BaseModel):
    """One scored news item in the company feed."""

    news_id: str = Field(description="The news item id")
    title: str = Field(description="Headline")
    url: str = Field(description="Source URL")
    publisher: str | None = Field(default=None, description="Publisher")
    published_at: str = Field(description="Publication timestamp (ISO 8601)")
    sentiment: SentimentPayload = Field(description="Document sentiment + aspects")


class NewsFeedResponse(BaseModel):
    """Response of ``GET /company/{ticker}/news``."""

    ticker: str = Field(description="The requested ticker")
    total: int = Field(description="Items in the window")
    items: list[NewsFeedItem] = Field(description="The feed, newest first")


class SeriesPoint(BaseModel):
    """One daily aggregate of the sentiment series."""

    date: str = Field(description="The day (ISO date)")
    mean_sentiment: float = Field(description="Mean document sentiment that day")
    article_count: int = Field(description="Articles that day")


class SentimentSeriesResponse(BaseModel):
    """Response of ``GET /company/{ticker}/sentiment-series``."""

    ticker: str = Field(description="The requested ticker")
    points: list[SeriesPoint] = Field(description="Daily aggregates, oldest first")


def _validate_window(window_days: int) -> int:
    """Reject out-of-band windows with 422 (bounded input, §2)."""
    if window_days not in _ALLOWED_WINDOWS:
        raise HTTPException(
            status_code=422,
            detail=f"window_days must be one of {list(_ALLOWED_WINDOWS)}",
        )
    return window_days


async def _require_company(session: AsyncSession, ticker: str) -> None:
    """404 with a generic message when the ticker is not tracked."""
    exists = await session.scalar(select(Company.ticker).where(Company.ticker == ticker.upper()))
    if exists is None:
        raise HTTPException(status_code=404, detail="Company not found")


@router.get("/company/{ticker}/news", response_model=NewsFeedResponse)
async def company_news(
    ticker: str,
    session: AsyncSession = _DB_SESSION,
    window_days: int = Query(default=30, description="Lookback window in days"),
) -> NewsFeedResponse:
    """The scored news feed for one company (design §7.2)."""
    _validate_window(window_days)
    ticker = ticker.upper()
    await _require_company(session, ticker)
    cutoff = datetime.now(tz=UTC) - timedelta(days=window_days)
    rows = (
        await session.execute(
            select(NewsItem, NewsSentiment)
            .join(NewsSentiment, NewsItem.news_id == NewsSentiment.news_id)
            .where(NewsItem.ticker == ticker, NewsItem.published_at >= cutoff)
            .order_by(NewsItem.published_at.desc())
        )
    ).all()
    items = [
        NewsFeedItem(
            news_id=news.news_id,
            title=news.title,
            url=news.url,
            publisher=news.publisher,
            published_at=news.published_at.isoformat(),
            sentiment=SentimentPayload(
                score=float(sentiment.doc_score),
                label=sentiment.doc_label,
                aspects=(sentiment.aspects_json or {}).get("aspects", []),
                model_name=sentiment.model_name,
                model_version=sentiment.model_version,
            ),
        )
        for news, sentiment in rows
    ]
    return NewsFeedResponse(ticker=ticker, total=len(items), items=items)


@router.get("/company/{ticker}/sentiment-series", response_model=SentimentSeriesResponse)
async def company_sentiment_series(
    ticker: str,
    session: AsyncSession = _DB_SESSION,
    window_days: int = Query(default=90, description="Lookback window in days"),
) -> SentimentSeriesResponse:
    """Daily sentiment aggregates for one company (design §7.2)."""
    _validate_window(window_days)
    ticker = ticker.upper()
    await _require_company(session, ticker)
    cutoff = datetime.now(tz=UTC) - timedelta(days=window_days)
    rows = (
        await session.execute(
            select(NewsItem.published_at, NewsSentiment.doc_score)
            .join(NewsSentiment, NewsItem.news_id == NewsSentiment.news_id)
            .where(NewsItem.ticker == ticker, NewsItem.published_at >= cutoff)
            .order_by(NewsItem.published_at.asc())
        )
    ).all()

    per_day: dict[str, list[float]] = {}
    for published_at, doc_score in rows:
        day = published_at.date().isoformat()
        per_day.setdefault(day, []).append(float(doc_score))

    points = [
        SeriesPoint(
            date=day,
            mean_sentiment=round(sum(values) / len(values), 4),
            article_count=len(values),
        )
        for day, values in sorted(per_day.items())
    ]
    return SentimentSeriesResponse(ticker=ticker, points=points)
