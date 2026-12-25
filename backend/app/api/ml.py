"""ML model endpoints: initialise (download + train + evaluate), report, and use-or-skip.

- ``GET  /api/v1/ml`` — latest model report, the user's settings, whether the
  model is used in the ranking, and the initialise run's progress.
- ``POST /api/v1/ml/initialize`` — start the background run (202): downloads
  the data the model trains on (prices, statements, valuation ratios), trains
  and validates the model, then publishes a ranking.
- ``POST /api/v1/ml/stop`` — stop that run.
- ``PUT  /api/v1/ml/settings`` — use the model or skip it; optionally accept a
  model below the quality gate.

One run at a time, shared with the full refresh. All routes go through
:func:`require_admin` (working agreement §2).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import pipeline as pipeline_api
from app.api.admin import require_admin
from app.api.deps import get_db_session
from app.ml.registry import AUC_GATE
from app.ml.settings import GateState, MlSettings, load_gate_state, save_settings
from app.pipeline.controller import (
    ACTIVE_STATES,
    PipelineConflictError,
    PipelineController,
    PipelineStatus,
    RunContext,
)

router = APIRouter(
    prefix="/api/v1/ml",
    tags=["ml"],
    dependencies=[Depends(require_admin)],
)

_DB_SESSION = Depends(get_db_session)


async def _default_runner(ctx: RunContext) -> None:
    """Build the real providers lazily and run the ML-scoped pipeline."""
    from app.pipeline.wiring import build_default_runner

    runner = await build_default_runner(scope="ml")
    await runner(ctx)


_controller = PipelineController(_default_runner)


class MlSettingsModel(BaseModel):
    """The user's choice about the ML model."""

    enabled: bool = Field(description="Use the ML model in the ranking (default on)")
    override_gate: bool = Field(
        description="Use the model even when its AUC is below the quality gate"
    )


class MlFold(BaseModel):
    """Walk-forward validation of one test year."""

    train_year: int = Field(description="Last year included in training")
    test_year: int = Field(description="Held-out year")
    auc: float | None = Field(description="ROC AUC, 0.5 = coin flip; null for a single-class year")
    accuracy: float | None = Field(description="Directional accuracy, decimal fraction")
    precision: float | None = Field(description="Precision of the positive class, decimal fraction")
    recall: float | None = Field(description="Recall of the positive class, decimal fraction")
    n_train: int = Field(description="Training rows")
    n_test: int = Field(description="Test rows")


class MlFeatureImportance(BaseModel):
    """One feature's share of the model's decisions."""

    feature: str = Field(description="Feature name")
    importance: float = Field(description="Relative importance, 0..1")


class MlModelReport(BaseModel):
    """The latest trained model and how well it predicted past years."""

    trained_at: str = Field(description="When training finished (UTC ISO 8601)")
    model_name: str = Field(description="Model family")
    model_version: str = Field(description="Unique model version")
    status: str = Field(description="ok | below_gate | skipped")
    passed_gate: bool = Field(description="Mean AUC reached the quality gate")
    gate_auc: float = Field(description="Minimum mean AUC required (0.65)")
    mean_auc: float | None = Field(description="Mean out-of-sample AUC across test years")
    rows_train: int = Field(description="Labelled rows the model trained on")
    tickers_scored: int = Field(description="Companies the model produced a score for")
    positive_rate: float | None = Field(description="Share of training rows labelled positive")
    reason: str | None = Field(description="Why the model was skipped or fell below the gate")
    folds: list[MlFold] = Field(description="Per-year walk-forward validation")
    feature_importance: list[MlFeatureImportance] = Field(description="Top features")


class MlStatus(BaseModel):
    """Everything the dashboard's ML panel shows."""

    settings: MlSettingsModel = Field(description="The user's choices")
    effective: bool = Field(description="Whether the ML pillar is used in the ranking now")
    effective_reason: str = Field(description="Plain-language explanation of `effective`")
    model: MlModelReport | None = Field(description="Latest training attempt, null if never run")
    run: PipelineStatus = Field(description="The initialise run's progress")


def _report(state: GateState) -> MlModelReport | None:
    run = state.run
    if run is None:
        return None
    report = run.report_json or {}
    return MlModelReport(
        trained_at=run.trained_at.isoformat(),
        model_name=run.model_name,
        model_version=run.model_version or "",
        status=run.status,
        passed_gate=run.passed_gate,
        gate_auc=AUC_GATE,
        mean_auc=float(run.mean_auc) if run.mean_auc is not None else None,
        rows_train=run.rows_train,
        tickers_scored=run.tickers_scored,
        positive_rate=report.get("positive_rate"),
        reason=run.reason,
        folds=[MlFold(**fold) for fold in report.get("folds", [])],
        feature_importance=[MlFeatureImportance(**f) for f in report.get("feature_importance", [])],
    )


def _status(state: GateState) -> MlStatus:
    return MlStatus(
        settings=MlSettingsModel(
            enabled=state.settings.enabled, override_gate=state.settings.override_gate
        ),
        effective=state.in_use,
        effective_reason=state.reason,
        model=_report(state),
        run=_controller.status(),
    )


def _conflict(message: str) -> HTTPException:
    return HTTPException(status_code=409, detail=message)


@router.get("", response_model=MlStatus)
async def get_ml_status(session: AsyncSession = _DB_SESSION) -> MlStatus:
    """Latest ML report, the user's settings, and the initialise run's progress."""
    return _status(await load_gate_state(session))


@router.post("/initialize", response_model=PipelineStatus, status_code=202)
async def initialize_ml() -> PipelineStatus:
    """Download the training data, train + validate the model, then re-rank (background)."""
    if pipeline_api.controller().status().state in ACTIVE_STATES:
        raise _conflict("A full refresh is in progress.")
    try:
        return _controller.start()
    except PipelineConflictError as exc:
        raise _conflict(str(exc)) from exc


@router.post("/stop", response_model=PipelineStatus)
async def stop_ml() -> PipelineStatus:
    """Stop the initialise run; data already stored is kept."""
    try:
        return _controller.stop()
    except PipelineConflictError as exc:
        raise _conflict(str(exc)) from exc


@router.put("/settings", response_model=MlStatus)
async def update_ml_settings(
    body: MlSettingsModel, session: AsyncSession = _DB_SESSION
) -> MlStatus:
    """Use the ML model or skip it; takes effect on the next scoring run."""
    await save_settings(session, MlSettings(enabled=body.enabled, override_gate=body.override_gate))
    return _status(await load_gate_state(session))
