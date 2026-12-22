"""Database session dependency for API routes (P2.7).

Routes declare ``session: AsyncSession = Depends(get_db_session)``; tests
override this dependency to yield the test session (no mocked DB — the
same session the test seeded).
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session_factory


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Yield one session per request from the application factory."""
    factory = get_session_factory()
    async with factory() as session:
        yield session
