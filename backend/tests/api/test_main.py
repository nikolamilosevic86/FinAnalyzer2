"""Tests for the FastAPI application factory and health endpoints."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.core.config import Settings
from app.main import create_app
from httpx import ASGITransport, AsyncClient


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Build settings from env for the app under test."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/fin")
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    """Async client bound to the app, with CORS headers observable."""
    app = create_app(settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


async def test_healthz_returns_ok(client: AsyncClient) -> None:
    """Liveness probe responds ok without auth or database."""
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_healthz_v1_reports_feature_flag(client: AsyncClient, settings: Settings) -> None:
    """Versioned health probe reports the narrative LLM flag state."""
    response = await client.get("/api/v1/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["narrative_llm_enabled"] == str(settings.narrative_llm_enabled).lower()


async def test_cors_allows_configured_origin(client: AsyncClient, settings: Settings) -> None:
    """Requests from the configured frontend origin are allowed."""
    origin = settings.cors_origins[0]
    response = await client.get("/healthz", headers={"Origin": origin})
    assert response.headers.get("access-control-allow-origin") == origin


async def test_cors_rejects_unknown_origin(client: AsyncClient) -> None:
    """Requests from an unconfigured origin get no CORS grant."""
    response = await client.get("/healthz", headers={"Origin": "http://evil.example"})
    assert response.headers.get("access-control-allow-origin") is None


async def test_openapi_docs_available(client: AsyncClient) -> None:
    """OpenAPI schema is generated from the typed models."""
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    assert "FinAnalyzer 2 API" in response.json()["info"]["title"]
