"""Pipeline endpoints: the dashboard's "Refresh all data" control.

- ``GET  /api/v1/pipeline`` — pollable status snapshot.
- ``POST /api/v1/pipeline/start`` — start a background run (202).
- ``POST /api/v1/pipeline/pause`` / ``resume`` / ``stop`` — control it.

One run at a time, in-process (single-user v1). Control actions that do not
fit the current state return 409 problem+json. All routes go through the
shared :func:`require_admin` dependency (working agreement §2); the API is
localhost-bound by default.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.admin import require_admin
from app.pipeline.controller import (
    ACTIVE_STATES,
    PipelineConflictError,
    PipelineController,
    PipelineStatus,
    RunContext,
)

router = APIRouter(
    prefix="/api/v1/pipeline",
    tags=["pipeline"],
    dependencies=[Depends(require_admin)],
)


async def _default_runner(ctx: RunContext) -> None:
    """Build the real providers lazily (no credentials needed at import) and run."""
    from app.pipeline.wiring import build_default_runner

    runner = await build_default_runner()
    await runner(ctx)


_controller = PipelineController(_default_runner)


def controller() -> PipelineController:
    """The singleton controller (also consulted by the ML run to avoid overlapping runs)."""
    return _controller


def _conflict(exc: PipelineConflictError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


@router.get("", response_model=PipelineStatus)
async def get_pipeline_status() -> PipelineStatus:
    """Current pipeline state, stage progress and the number of published scoring runs."""
    return _controller.status()


@router.post("/start", response_model=PipelineStatus, status_code=202)
async def start_pipeline() -> PipelineStatus:
    """Start the full refresh in the background (data syncs, sentiment, scoring)."""
    from app.api import ml as ml_api

    if ml_api._controller.status().state in ACTIVE_STATES:
        raise HTTPException(status_code=409, detail="The ML model is being initialised.")
    try:
        return _controller.start()
    except PipelineConflictError as exc:
        raise _conflict(exc) from exc


@router.post("/pause", response_model=PipelineStatus)
async def pause_pipeline() -> PipelineStatus:
    """Pause after the batch in flight finishes."""
    try:
        return _controller.pause()
    except PipelineConflictError as exc:
        raise _conflict(exc) from exc


@router.post("/resume", response_model=PipelineStatus)
async def resume_pipeline() -> PipelineStatus:
    """Resume a paused run."""
    try:
        return _controller.resume()
    except PipelineConflictError as exc:
        raise _conflict(exc) from exc


@router.post("/stop", response_model=PipelineStatus)
async def stop_pipeline() -> PipelineStatus:
    """Stop after the batch in flight finishes; already-stored data is kept."""
    try:
        return _controller.stop()
    except PipelineConflictError as exc:
        raise _conflict(exc) from exc
