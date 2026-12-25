"""Universe scope API: choose the common core universe or the full screened set."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.db.models import Company

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession


def test_scope_defaults_to_core_with_counts(client: TestClient, db_session: AsyncSession) -> None:
    import asyncio

    async def seed() -> None:
        db_session.add_all(
            [
                Company(ticker="A", name="A", currency="USD", is_sp500=True),
                Company(ticker="B", name="B", currency="USD", is_nasdaq100=True),
                Company(ticker="C", name="C", currency="USD"),
            ]
        )
        await db_session.commit()

    asyncio.run(seed())

    body = client.get("/api/v1/universe/scope").json()

    assert body == {"scope": "core", "core_count": 2, "full_count": 3}


def test_scope_can_be_switched_and_persists(client: TestClient) -> None:
    response = client.put("/api/v1/universe/scope", json={"scope": "full"})

    assert response.status_code == 200
    assert response.json()["scope"] == "full"
    assert client.get("/api/v1/universe/scope").json()["scope"] == "full"


def test_scope_rejects_unknown_values(client: TestClient) -> None:
    response = client.put("/api/v1/universe/scope", json={"scope": "everything"})

    assert response.status_code == 422


def test_scope_cannot_change_while_a_run_is_active(client: TestClient) -> None:
    import asyncio

    from app.api import pipeline as pipeline_api
    from app.pipeline.controller import PipelineController, RunContext

    async def runner(ctx: RunContext) -> None:
        while True:
            await ctx.checkpoint()
            await asyncio.sleep(0.01)

    original = pipeline_api._controller
    pipeline_api._controller = PipelineController(runner)
    try:
        assert client.post("/api/v1/pipeline/start").status_code == 202
        response = client.put("/api/v1/universe/scope", json={"scope": "full"})
        assert response.status_code == 409
        client.post("/api/v1/pipeline/stop")
    finally:
        pipeline_api._controller = original
