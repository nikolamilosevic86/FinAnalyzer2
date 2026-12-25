"""Pipeline API tests: start/pause/resume/stop/status over HTTP.

The route layer is exercised through the real FastAPI app with the
controller swapped for one driven by a gated fake runner.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from app.api import pipeline as pipeline_api
from app.pipeline.controller import PipelineController, RunContext
from fastapi.testclient import TestClient


@pytest.fixture
def gated(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Replace the singleton controller with one that waits at a checkpoint loop."""

    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages([("prices", "Prices")])
        ctx.begin_stage("prices", total=10)
        while True:
            await ctx.checkpoint()
            await asyncio.sleep(0.01)

    monkeypatch.setattr(pipeline_api, "_controller", PipelineController(runner))
    yield


def test_status_is_idle_initially(client: TestClient, gated: None) -> None:
    body = client.get("/api/v1/pipeline").json()

    assert body["state"] == "idle"
    assert body["run_id"] is None
    assert body["stages"] == []


def test_start_returns_202_and_running_status(client: TestClient, gated: None) -> None:
    response = client.post("/api/v1/pipeline/start")

    assert response.status_code == 202
    assert response.json()["state"] == "running"
    assert response.json()["run_id"].startswith("pipeline-")
    client.post("/api/v1/pipeline/stop")


def test_second_start_conflicts_with_problem_json(client: TestClient, gated: None) -> None:
    client.post("/api/v1/pipeline/start")

    response = client.post("/api/v1/pipeline/start")

    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    assert "already" in response.json()["detail"].lower()
    client.post("/api/v1/pipeline/stop")


def test_pause_then_resume_then_stop(client: TestClient, gated: None) -> None:
    client.post("/api/v1/pipeline/start")

    assert client.post("/api/v1/pipeline/pause").json()["state"] in ("pausing", "paused")
    assert client.post("/api/v1/pipeline/resume").json()["state"] == "running"
    assert client.post("/api/v1/pipeline/stop").json()["state"] == "stopping"


@pytest.mark.parametrize("action", ["pause", "resume", "stop"])
def test_control_actions_without_a_run_return_409(
    client: TestClient, gated: None, action: str
) -> None:
    response = client.post(f"/api/v1/pipeline/{action}")

    assert response.status_code == 409


def test_pipeline_routes_use_the_admin_dependency(client: TestClient) -> None:
    from app.api.admin import require_admin

    routes = []
    for route in client.app.routes:
        original = getattr(route, "original_router", None)
        routes.extend(original.routes if original is not None else [route])
    pipeline_routes = [
        r for r in routes if str(getattr(r, "path", "")).startswith("/api/v1/pipeline")
    ]

    assert pipeline_routes
    for route in pipeline_routes:
        deps = [d.call for d in route.dependant.dependencies]
        assert require_admin in deps
