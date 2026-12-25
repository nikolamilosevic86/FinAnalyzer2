"""ML API tests: status/report, initialise run, and the use-the-model settings."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from app.api import ml as ml_api
from app.api import pipeline as pipeline_api
from app.db.models import MlTrainingRun
from app.pipeline.controller import PipelineController, RunContext
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
def gated(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages([("prices", "Prices")])
        ctx.begin_stage("prices", total=10)
        while True:
            await ctx.checkpoint()
            await asyncio.sleep(0.01)

    monkeypatch.setattr(ml_api, "_controller", PipelineController(runner))
    monkeypatch.setattr(pipeline_api, "_controller", PipelineController(runner))
    yield


def _report_run(status: str = "ok", *, passed: bool = True, auc: float = 0.71) -> MlTrainingRun:
    return MlTrainingRun(
        trained_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        as_of=date(2026, 12, 25),
        status=status,
        passed_gate=passed,
        model_name="random_forest",
        model_version="random_forest-20261225-abc",
        mean_auc=auc,
        rows_train=1200,
        tickers_scored=500,
        reason=None if passed else "model did not pass the AUC gate (auc=0.540, gate=0.65)",
        report_json={
            "positive_rate": 0.42,
            "folds": [
                {
                    "train_year": 2019,
                    "test_year": 2020,
                    "auc": auc,
                    "accuracy": 0.6,
                    "precision": 0.5,
                    "recall": 0.4,
                    "n_train": 300,
                    "n_test": 100,
                },
                {
                    "train_year": 2020,
                    "test_year": 2021,
                    "auc": None,
                    "accuracy": None,
                    "precision": None,
                    "recall": None,
                    "n_train": 400,
                    "n_test": 100,
                },
            ],
            "feature_importance": [{"feature": "pe_ratio", "importance": 0.2}],
        },
    )


def test_status_without_a_model_defaults_to_enabled_and_idle(
    client: TestClient, gated: None
) -> None:
    body = client.get("/api/v1/ml").json()

    assert body["model"] is None
    assert body["settings"] == {"enabled": True, "override_gate": False}
    assert body["run"]["state"] == "idle"
    assert body["effective_reason"]


async def test_status_reports_the_latest_model_and_its_validation(
    client: TestClient, db_session: AsyncSession, gated: None
) -> None:
    db_session.add(_report_run())
    await db_session.commit()

    body = client.get("/api/v1/ml").json()

    model = body["model"]
    assert model["status"] == "ok" and model["passed_gate"] is True
    assert model["gate_auc"] == 0.65
    assert model["mean_auc"] == pytest.approx(0.71)
    assert model["rows_train"] == 1200 and model["tickers_scored"] == 500
    assert model["positive_rate"] == pytest.approx(0.42)
    assert [f["test_year"] for f in model["folds"]] == [2020, 2021]
    assert model["folds"][1]["auc"] is None
    assert model["feature_importance"][0]["feature"] == "pe_ratio"
    assert body["effective"] is True


async def test_below_gate_model_is_not_effective_until_overridden(
    client: TestClient, db_session: AsyncSession, gated: None
) -> None:
    db_session.add(_report_run("below_gate", passed=False, auc=0.54))
    await db_session.commit()

    before = client.get("/api/v1/ml").json()
    after = client.put("/api/v1/ml/settings", json={"enabled": True, "override_gate": True}).json()

    assert before["effective"] is False and "below the quality gate" in before["effective_reason"]
    assert after["effective"] is True
    assert after["settings"] == {"enabled": True, "override_gate": True}


def test_switching_the_model_off_is_persisted(client: TestClient, gated: None) -> None:
    response = client.put("/api/v1/ml/settings", json={"enabled": False, "override_gate": False})

    assert response.status_code == 200
    assert response.json()["effective"] is False
    assert client.get("/api/v1/ml").json()["settings"]["enabled"] is False


def test_settings_reject_non_boolean_values(client: TestClient, gated: None) -> None:
    response = client.put("/api/v1/ml/settings", json={"enabled": "maybe", "override_gate": 5})

    assert response.status_code == 422


def test_initialize_starts_a_run_and_stop_ends_it(client: TestClient, gated: None) -> None:
    started = client.post("/api/v1/ml/initialize")

    assert started.status_code == 202
    assert started.json()["state"] == "running"
    assert client.get("/api/v1/ml").json()["run"]["state"] == "running"
    assert client.post("/api/v1/ml/initialize").status_code == 409

    stopped = client.post("/api/v1/ml/stop")

    assert stopped.status_code == 200


def test_stop_without_a_run_is_a_conflict(client: TestClient, gated: None) -> None:
    assert client.post("/api/v1/ml/stop").status_code == 409


def test_initialize_is_refused_while_the_full_refresh_runs(client: TestClient, gated: None) -> None:
    assert client.post("/api/v1/pipeline/start").status_code == 202

    response = client.post("/api/v1/ml/initialize")

    assert response.status_code == 409


def test_full_refresh_is_refused_while_the_model_initialises(
    client: TestClient, gated: None
) -> None:
    assert client.post("/api/v1/ml/initialize").status_code == 202

    assert client.post("/api/v1/pipeline/start").status_code == 409
