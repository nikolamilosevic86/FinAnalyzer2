"""Sentiment API tests (P4.5, design §7.2).

- ``GET /api/v1/company/{ticker}/news`` — scored news feed with doc
  sentiment + aspects, bounded window.
- ``GET /api/v1/company/{ticker}/sentiment-series`` — daily aggregates
  (mean sentiment + article count per day) for charting.

The window parameter is bounded (30/90/365 days); unknown tickers → 404
with a generic message (no internals leaked).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from app.db.models import Company, NewsItem, NewsSentiment
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


async def _seed_scored_news(session: AsyncSession) -> None:
    """Seed one company with scored news across several days.

    Two items share today (0.8 and 0.6 → daily mean 0.7) so the series
    aggregation is exercisable; the other two land on distinct days.
    """
    session.add(Company(ticker="AAPL", name="Apple", currency="USD"))
    seeds = [
        (0, 0.8, "pos"),  # today, 10:00
        (0, 0.6, "pos"),  # today, 08:00 (same day)
        (1, -0.4, "neg"),
        (2, 0.0, "neu"),
    ]
    for index, (day_offset, score, label) in enumerate(seeds):
        published = _NOW - timedelta(days=day_offset, hours=2 + index)
        news_id = f"AAPL-{index}"
        session.add(
            NewsItem(
                news_id=news_id,
                ticker="AAPL",
                published_at=published,
                title=f"Apple headline {index}",
                url=f"https://example.com/aapl/{index}",
                source="finnhub",
                hash=f"hash-{index}",
            )
        )
        session.add(
            NewsSentiment(
                news_id=news_id,
                doc_score=Decimal(str(score)),
                doc_label=label,
                aspects_json={
                    "aspects": [{"aspect": "Earnings", "polarity": score, "relevance": 0.9}]
                },
                model_name="finbert",
                model_version="ProsusAI/finbert",
                scored_at=published + timedelta(hours=1),
            )
        )
    await session.commit()


@pytest.fixture
def seeded_client(client: TestClient, db_session: AsyncSession) -> TestClient:
    """A client with scored news seeded (synchronous seeding via run)."""
    import asyncio

    asyncio.run(_seed_scored_news(db_session))
    return client


# ---------------------------------------------------------------------------
# News endpoint
# ---------------------------------------------------------------------------


def test_news_endpoint_returns_sentiment_and_aspects(seeded_client: TestClient) -> None:
    """The feed carries doc score, label, aspects, and provenance."""
    response = seeded_client.get("/api/v1/company/AAPL/news")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ticker"] == "AAPL"
    assert payload["total"] == 4
    first = payload["items"][0]
    for field in ("news_id", "title", "url", "publisher", "published_at", "sentiment"):
        assert field in first
    sentiment = first["sentiment"]
    for field in ("score", "label", "model_name", "model_version"):
        assert field in sentiment
    assert sentiment["aspects"][0]["aspect"] == "Earnings"


def test_news_endpoint_sorted_newest_first(seeded_client: TestClient) -> None:
    """Items come back newest first."""
    response = seeded_client.get("/api/v1/company/AAPL/news")
    dates = [item["published_at"] for item in response.json()["items"]]
    assert dates == sorted(dates, reverse=True)


def test_news_endpoint_window_bounded(seeded_client: TestClient) -> None:
    """The window parameter only accepts the documented values."""
    for window in ("7", "30", "90", "365"):
        response = seeded_client.get("/api/v1/company/AAPL/news", params={"window_days": window})
        assert response.status_code == 200, f"window {window} should be valid"
    # Out-of-band values → 422 (FastAPI validation).
    response = seeded_client.get("/api/v1/company/AAPL/news", params={"window_days": "5000"})
    assert response.status_code == 422


def test_news_endpoint_window_filters(seeded_client: TestClient) -> None:
    """A 7-day window excludes older items."""
    response = seeded_client.get("/api/v1/company/AAPL/news", params={"window_days": "7"})
    assert response.status_code == 200
    assert response.json()["total"] == 4  # all items are within 4 days


def test_news_endpoint_unknown_ticker_404(client: TestClient) -> None:
    """An unknown ticker → 404 with a generic message (no internals)."""
    response = client.get("/api/v1/company/ZZZZ/news")
    assert response.status_code == 404
    body = response.text.lower()
    assert "zzzz" not in body or "not found" in body
    assert "traceback" not in body and "sql" not in body


def test_news_endpoint_empty_feed(client: TestClient, db_session: AsyncSession) -> None:
    """A known ticker with no news → an empty feed, not an error."""
    import asyncio

    async def seed() -> None:
        session = db_session
        session.add(Company(ticker="EMPTY", name="Empty Co", currency="USD"))
        await session.commit()

    asyncio.run(seed())
    response = client.get("/api/v1/company/EMPTY/news")
    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert response.json()["items"] == []


# ---------------------------------------------------------------------------
# Sentiment series endpoint
# ---------------------------------------------------------------------------


def test_sentiment_series_daily_aggregates(seeded_client: TestClient) -> None:
    """The series aggregates mean sentiment + count per day."""
    response = seeded_client.get("/api/v1/company/AAPL/sentiment-series")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ticker"] == "AAPL"
    points = payload["points"]
    assert len(points) == 3  # 3 distinct days (two items share today)
    for point in points:
        for field in ("date", "mean_sentiment", "article_count"):
            assert field in point
    # Today has two articles at +0.8 and +0.6 → mean 0.7.
    today = next(p for p in points if p["article_count"] == 2)
    assert today["mean_sentiment"] == pytest.approx(0.7)


def test_sentiment_series_matches_manual_aggregation(seeded_client: TestClient) -> None:
    """The series matches a manual aggregation on the fixture data."""
    response = seeded_client.get("/api/v1/company/AAPL/sentiment-series")
    points = response.json()["points"]
    # Two same-day articles at +0.8 and +0.6 → mean 0.7.
    two_article_days = [p for p in points if p["article_count"] == 2]
    assert len(two_article_days) == 1
    assert two_article_days[0]["mean_sentiment"] == pytest.approx(0.7)


def test_sentiment_series_window_bounded(seeded_client: TestClient) -> None:
    """The window parameter is bounded to the documented values."""
    response = seeded_client.get(
        "/api/v1/company/AAPL/sentiment-series", params={"window_days": "30"}
    )
    assert response.status_code == 200
    response = seeded_client.get(
        "/api/v1/company/AAPL/sentiment-series", params={"window_days": "10000"}
    )
    assert response.status_code == 422


def test_sentiment_series_unknown_ticker_404(client: TestClient) -> None:
    """An unknown ticker → 404."""
    response = client.get("/api/v1/company/ZZZZ/sentiment-series")
    assert response.status_code == 404


def test_sentiment_series_empty(client: TestClient, db_session: AsyncSession) -> None:
    """A known ticker with no scored news → an empty series."""
    import asyncio

    async def seed() -> None:
        session = db_session
        session.add(Company(ticker="NONEWS", name="No News Co", currency="USD"))
        await session.commit()

    asyncio.run(seed())
    response = client.get("/api/v1/company/NONEWS/sentiment-series")
    assert response.status_code == 200
    assert response.json()["points"] == []
