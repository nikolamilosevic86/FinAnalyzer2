"""Shared pytest fixtures and configuration."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.db.base import Base
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Provide a session over an in-memory database with all tables created.

    Tests run on SQLite in-memory for speed; CI runs the same suite against a
    Postgres service container (working agreement §1: no mocked DB tests —
    these tests exercise real SQL against a real engine).
    """
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()
