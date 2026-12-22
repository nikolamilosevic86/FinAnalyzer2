"""Async database engine and session factory (design §5.2).

The engine is created lazily from settings so importing this module never
requires environment configuration (tests inject their own sessions).
"""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine:
    """Return the cached application engine built from settings."""
    url = get_settings().database_url.get_secret_value()
    return create_async_engine(url, pool_pre_ping=True)


def get_session_factory(engine: AsyncEngine | None = None) -> async_sessionmaker[AsyncSession]:
    """Return a session factory bound to ``engine`` (default: app engine)."""
    return async_sessionmaker(engine or get_engine(), expire_on_commit=False)
