"""Shared test app factory with DB session override (P2.7).

API tests run against the real app with the ``get_db_session`` dependency
overridden to yield the test's ``db_session`` — no mocked DB, just the
same session the test seeded.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
from app.core.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class SettingsStub(Settings):
    """Settings that skip the required database_url env var."""

    def __init__(self) -> None:
        super().__init__(
            database_url="sqlite+aiosqlite://",  # never connected (overridden)
            cors_origins=["http://localhost:5173"],
            api_host="127.0.0.1",
            api_port=8000,
            narrative_llm_enabled=False,
            log_level="INFO",
        )


@pytest.fixture
def client(db_session: AsyncSession) -> TestClient:
    """TestClient with the DB session dependency bound to the test session."""
    from app.api.deps import get_db_session

    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app = create_app(SettingsStub())
    app.dependency_overrides[get_db_session] = override_session
    return TestClient(app, raise_server_exceptions=False)
