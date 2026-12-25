"""Admin & health endpoint tests (P1.7, design §7.2).

All admin routes go through the shared ``require_admin`` dependency
(working agreement §2: never inline auth checks in handlers). Health
reports provider status + freshness; the provider-test endpoint triggers
the contract suite.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import pytest
from app.ingestion.base import DataProvider, NoDataError
from app.main import create_app
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class SettingsStub:
    """Minimal settings for the app factory."""

    database_url: str = ""
    cors_origins: list[str] = ["http://localhost:5173"]
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    narrative_llm_enabled: bool = False
    finnhub_api_key: str = ""
    fred_api_key: str = ""
    log_level: str = "INFO"


@pytest.fixture
def client(db_session: AsyncSession) -> TestClient:
    """A TestClient over a freshly built app with the DB session overridden."""
    from app.api.deps import get_db_session

    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app = create_app(SettingsStub())
    app.dependency_overrides[get_db_session] = override_session
    return TestClient(app, raise_server_exceptions=False)


def test_admin_routes_require_dependency(client: TestClient) -> None:
    """Admin routes are wired through require_admin (dependency present)."""
    from app.api.admin import require_admin

    # This FastAPI version wraps included routers in _IncludedRouter.
    routes: list[Any] = []
    for route in client.app.routes:
        original = getattr(route, "original_router", None)
        routes.extend(original.routes if original is not None else [route])

    admin_routes = [
        route for route in routes if str(getattr(route, "path", "")).startswith("/api/v1/admin")
    ]
    assert admin_routes, "no admin routes registered"
    for route in admin_routes:
        dependencies = route.dependencies
        assert any(
            getattr(dep.dependency, "__name__", "") == "require_admin" for dep in dependencies
        ), f"{route.path} missing require_admin dependency"
    # The shared dependency exists and is importable (no inline checks).
    assert callable(require_admin)


def test_health_reports_provider_status(client: TestClient) -> None:
    """GET /api/v1/admin/health returns freshness + provider sections."""
    response = client.get("/api/v1/admin/health")
    assert response.status_code == 200
    payload = response.json()
    assert "freshness" in payload
    assert "providers" in payload
    domains = {entry["domain"] for entry in payload["freshness"]}
    assert {"prices", "news", "analysts", "fundamentals", "statements"} <= domains


def test_healthz_public(client: TestClient) -> None:
    """The liveness probe stays public and cheap."""
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_provider_test_endpoint_triggers_contract_suite(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /admin/providers/{name}/test runs the contract suite."""
    captured: dict[str, Any] = {}

    class BrokenProvider(DataProvider):
        name = "broken"

        async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
            raise NoDataError(f"broken: no data for {ticker}")

    async def fake_run_suite(provider_name: str) -> list[dict[str, Any]]:
        captured["provider"] = provider_name
        return [
            {
                "provider": provider_name,
                "domain": "prices",
                "check": "schema",
                "passed": False,
                "detail": "raised: broken: no data for AAPL",
            }
        ]

    monkeypatch.setattr("app.api.admin.run_provider_suite", fake_run_suite)
    response = client.post("/api/v1/admin/providers/broken/test")

    assert response.status_code == 200
    assert captured["provider"] == "broken"
    results = response.json()["results"]
    assert results[0]["passed"] is False


def test_providers_endpoint_lists_status(client: TestClient) -> None:
    """GET /api/v1/admin/providers returns per-provider status entries."""
    response = client.get("/api/v1/admin/providers")
    assert response.status_code == 200
    providers = response.json()["providers"]
    assert isinstance(providers, list)


def test_admin_refresh_triggers_scope(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /api/v1/admin/refresh accepts a bounded scope enum and starts its job."""
    started: list[str] = []
    monkeypatch.setattr("app.api.admin._start_job", started.append)

    response = client.post("/api/v1/admin/refresh?scope=prices")

    assert response.status_code == 202
    assert response.json() == {"scope": "prices", "job": "price_sync", "status": "started"}
    assert started == ["price_sync"]


@pytest.mark.parametrize(
    ("scope", "job"),
    [
        ("universe", "universe_refresh"),
        ("fundamentals", "fundamentals_sync"),
        ("news", "news_sync_us"),
        ("analysts", "analyst_sync"),
        ("statements", "statements_sync"),
        ("scoring", "scoring_run"),
        ("derived", "derived_fundamentals"),
        ("sentiment", "sentiment_scoring"),
    ],
)
def test_admin_refresh_maps_every_scope_to_a_registered_job(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, scope: str, job: str
) -> None:
    """Every scope maps to a job the scheduler registry actually knows."""
    from app.core.scheduler import build_registry

    started: list[str] = []
    monkeypatch.setattr("app.api.admin._start_job", started.append)

    response = client.post(f"/api/v1/admin/refresh?scope={scope}")

    assert response.status_code == 202
    assert started == [job]
    assert build_registry().get(job) is not None


def test_admin_refresh_rejects_unknown_scope(client: TestClient) -> None:
    """An unknown scope is rejected with 422 (bounded input, §2)."""
    response = client.post("/api/v1/admin/refresh?scope=everything")
    assert response.status_code == 422


def test_health_reports_the_persisted_provider_status(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Status comes from provider_health (canary results), not a fresh in-memory chain."""
    import asyncio
    from datetime import UTC, datetime

    from app.db.models import ProviderHealth

    async def seed() -> None:
        db_session.add(
            ProviderHealth(
                provider="yfinance",
                domain="prices",
                last_success_at=datetime(2026, 12, 25, tzinfo=UTC),
                consecutive_failures=0,
                status="healthy",
            )
        )
        db_session.add(
            ProviderHealth(
                provider="edgar",
                domain="statements",
                last_failure_at=datetime(2026, 12, 25, tzinfo=UTC),
                consecutive_failures=6,
                status="open",
            )
        )
        await db_session.commit()

    asyncio.run(seed())
    health = {
        p["name"]: p["status"] for p in client.get("/api/v1/admin/health").json()["providers"]
    }
    listed = {
        p["name"]: p["status"] for p in client.get("/api/v1/admin/providers").json()["providers"]
    }

    assert health["yfinance"] == "healthy"
    assert health["edgar"] == "open"
    assert health["finnhub"] == "unknown"  # never probed
    assert listed == health


def test_refresh_is_refused_while_the_same_job_runs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.admin as admin

    monkeypatch.setattr(admin, "_job_is_running", lambda name: name == "price_sync")

    busy = client.post("/api/v1/admin/refresh?scope=prices")

    assert busy.status_code == 409
