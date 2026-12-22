"""Freshness & staleness service tests — DB-backed map (P1.6).

The service computes per-domain freshness from the latest timestamps in
the database for the UI banner + ``/admin/health``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.db.models import Company, NewsItem, PriceDaily
from app.sync.freshness import freshness_map
from sqlalchemy.ext.asyncio import AsyncSession


async def test_freshness_map_reads_latest_timestamps(db_session: AsyncSession) -> None:
    """The map reflects the latest stored data per domain."""
    db_session.add(Company(ticker="AAPL", name="Apple", currency="USD"))
    db_session.add(
        PriceDaily(
            ticker="AAPL",
            date=datetime.now(tz=UTC).date(),
            open=1,
            high=1,
            low=1,
            close=1,
            adj_close=1,
            volume=1,
        )
    )
    db_session.add(
        NewsItem(
            news_id="n1",
            ticker="AAPL",
            published_at=datetime.now(tz=UTC) - timedelta(hours=36),
            title="t",
            url="https://example.com/t",
            source="test",
            hash="h1",
        )
    )
    await db_session.commit()

    freshness = await freshness_map(db_session, ["AAPL"])
    levels = {entry.domain: entry.level for entry in freshness}

    assert levels["prices"] == "ok"
    assert levels["news"] == "amber"  # 36 h > 24 h threshold, < 2×
    assert levels["analysts"] == "red"  # no data at all


async def test_freshness_map_empty_db_all_red(db_session: AsyncSession) -> None:
    """An empty database reports red for every domain."""
    freshness = await freshness_map(db_session, ["AAPL"])
    assert all(entry.level == "red" for entry in freshness)
    assert {entry.domain for entry in freshness} >= {
        "prices",
        "news",
        "analysts",
        "fundamentals",
        "statements",
    }
