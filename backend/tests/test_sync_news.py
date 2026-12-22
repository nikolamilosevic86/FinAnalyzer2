"""News sync + dedup pipeline tests (P1.3).

Dedup happens before persistence (design §6.4): exact duplicates by URL
normalization + title hash are dropped; near-duplicates (embedding cosine
> 0.92) cluster to one representative. The sync is incremental (only new
items) and EU tickers run on the 4-hourly cycle.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.db.models import Company, NewsItem
from app.sync.news import (
    Deduplicator,
    NewsSyncResult,
    normalize_url,
    sync_news,
    title_hash,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class StubNewsProvider:
    """Provider returning canned news lists per ticker."""

    name = "stub-news"

    def __init__(self, items: dict[str, list[dict[str, Any]]]) -> None:
        self._items = items

    async def get_news(self, ticker: str) -> list[dict[str, Any]]:
        return self._items.get(ticker, [])


def _news_item(
    news_id: str,
    title: str,
    url: str,
    *,
    hours_ago: int = 1,
) -> dict[str, Any]:
    return {
        "news_id": news_id,
        "ticker": "AAPL",
        "published_at": (datetime.now(tz=UTC) - timedelta(hours=hours_ago)).isoformat(),
        "title": title,
        "summary": None,
        "url": url,
        "publisher": "Example Wire",
        "source": "stub-news",
    }


async def _seed_companies(session: AsyncSession, tickers: list[str]) -> None:
    for ticker in tickers:
        session.add(Company(ticker=ticker, name=ticker, currency="USD"))
    await session.commit()


def test_normalize_url_strips_tracking_params() -> None:
    """URL normalization removes tracking params and fragments."""
    assert (
        normalize_url("https://example.com/story?a=1&utm_source=x#top")
        == "https://example.com/story?a=1"
    )
    assert normalize_url("HTTPS://Example.COM/Story") == "https://example.com/story"


def test_title_hash_is_stable_and_normalized() -> None:
    """Title hash ignores case/punctuation so syndicated copies collide."""
    assert title_hash("Apple Beats Earnings!") == title_hash("apple beats earnings")
    assert title_hash("Apple Beats Earnings!") != title_hash("Apple Misses Earnings")


def test_news_dedup_by_url_hash() -> None:
    """Exact duplicates (same normalized URL) collapse to one item."""
    dedup = Deduplicator()
    items = [
        _news_item("n1", "Apple beats earnings", "https://example.com/a?utm_source=x"),
        _news_item("n2", "Apple beats earnings", "https://example.com/a"),
    ]
    kept = dedup.deduplicate(items)
    assert len(kept) == 1
    assert kept[0]["news_id"] == "n1"


def test_near_duplicate_headlines_clustered() -> None:
    """Near-identical headlines (cosine > 0.92) cluster to one representative."""
    dedup = Deduplicator()
    items = [
        _news_item("n1", "Apple reports record quarterly revenue", "https://example.com/1"),
        _news_item("n2", "Apple reports record quarterly revenue", "https://example.com/2"),
    ]
    kept = dedup.deduplicate(items)
    assert len(kept) == 1


def test_distinct_headlines_not_clustered() -> None:
    """Genuinely different stories survive dedup."""
    dedup = Deduplicator()
    items = [
        _news_item("n1", "Apple reports record quarterly revenue", "https://example.com/1"),
        _news_item("n2", "Apple faces antitrust probe in EU", "https://example.com/2"),
    ]
    kept = dedup.deduplicate(items)
    assert len(kept) == 2


async def test_sync_persists_deduped_items(db_session: AsyncSession) -> None:
    """Only deduplicated items are persisted."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubNewsProvider(
        {
            "AAPL": [
                _news_item("n1", "Apple beats earnings", "https://example.com/a?utm=x"),
                _news_item("n2", "Apple beats earnings", "https://example.com/a"),
                _news_item("n3", "Apple cuts guidance", "https://example.com/b"),
            ]
        }
    )
    result = await sync_news(db_session, provider, ["AAPL"])

    assert result.inserted == 2
    assert result.duplicates_skipped == 1
    count = await db_session.scalar(select(func.count()).select_from(NewsItem))
    assert count == 2


async def test_hourly_incremental_only_new_items(db_session: AsyncSession) -> None:
    """A second sync run inserts only items not already stored."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubNewsProvider(
        {
            "AAPL": [
                _news_item("n1", "Apple beats earnings", "https://example.com/a"),
                _news_item("n3", "Apple cuts guidance", "https://example.com/b"),
            ]
        }
    )
    await sync_news(db_session, provider, ["AAPL"])

    provider2 = StubNewsProvider(
        {
            "AAPL": [
                _news_item("n1", "Apple beats earnings", "https://example.com/a"),
                _news_item("n4", "Apple unveils new chip", "https://example.com/c"),
            ]
        }
    )
    result = await sync_news(db_session, provider2, ["AAPL"])

    assert result.inserted == 1
    count = await db_session.scalar(select(func.count()).select_from(NewsItem))
    assert count == 3


async def test_eu_tickers_4h_cycle(db_session: AsyncSession) -> None:
    """EU tickers sync through the EU cycle flag in the result."""
    db_session.add(Company(ticker="ASML", name="ASML", currency="EUR"))
    await db_session.commit()
    provider = StubNewsProvider(
        {"ASML": [_news_item("e1", "ASML wins order", "https://example.com/e1")]}
    )
    result = await sync_news(db_session, provider, ["ASML"], eu_tickers={"ASML"})

    assert result.inserted == 1
    assert result.cycles == {"ASML": "4h"}


async def test_news_sync_result_defaults() -> None:
    """NewsSyncResult starts empty."""
    result = NewsSyncResult()
    assert result.inserted == 0
    assert result.duplicates_skipped == 0
    assert result.cycles == {}
