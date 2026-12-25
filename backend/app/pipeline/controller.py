"""Pipeline controller: one pausable, stoppable background run (design §5.3).

The dashboard's "Refresh all data" button starts a single pipeline run that
walks the sync/analysis stages in order. The controller owns the lifecycle
state machine and a pollable snapshot; the runner (see
:mod:`app.pipeline.runner`) does the actual work and calls
:meth:`RunContext.checkpoint` between small batches, which is the only point
where pause/stop take effect — a batch in flight always finishes first.

State machine::

    idle/completed/stopped/failed --start--> running
    running --pause--> pausing --(checkpoint)--> paused --resume--> running
    running|pausing|paused --stop--> stopping --(checkpoint)--> stopped
    running --(runner returns)--> completed        running --(error)--> failed

The controller is in-process (one API replica, single-user v1); the run is
an :mod:`asyncio` task on the API's event loop and never blocks requests.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.core.logging import get_logger

logger = get_logger(__name__)

# Shown to the client instead of exception text (no internals/secrets, §2).
GENERIC_FAILURE_MESSAGE = "The refresh failed unexpectedly. See the server logs for details."


class PipelineState(StrEnum):
    """Lifecycle state of the pipeline."""

    IDLE = "idle"
    RUNNING = "running"
    PAUSING = "pausing"
    PAUSED = "paused"
    STOPPING = "stopping"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


ACTIVE_STATES = frozenset(
    {
        PipelineState.RUNNING,
        PipelineState.PAUSING,
        PipelineState.PAUSED,
        PipelineState.STOPPING,
    }
)


class PipelineConflictError(Exception):
    """Raised when a control action is invalid for the current state."""


class PipelineStopped(Exception):  # noqa: N818 - control-flow signal, not an error
    """Raised inside the runner at a checkpoint when the run was stopped."""


class StageStatus(BaseModel):
    """Progress of one pipeline stage."""

    name: str = Field(description="Stage key (e.g. 'prices')")
    label: str = Field(description="Human-readable stage name")
    status: str = Field(description="pending | running | done | skipped | failed")
    done: int = Field(default=0, description="Items processed so far")
    total: int = Field(default=0, description="Items to process (0 = unknown/none)")
    failed: int = Field(default=0, description="Items that failed (isolated, run continues)")


class PipelineStatus(BaseModel):
    """Pollable snapshot of the pipeline."""

    state: PipelineState = Field(description="Lifecycle state")
    run_id: str | None = Field(default=None, description="Id of the current/last run")
    started_at: datetime | None = Field(default=None, description="When the run started (UTC)")
    finished_at: datetime | None = Field(default=None, description="When the run ended (UTC)")
    current_stage: str | None = Field(default=None, description="Stage currently running")
    message: str = Field(default="", description="Short human-readable progress message")
    progress: float = Field(default=0.0, description="Overall progress, 0.0-1.0")
    published_runs: int = Field(
        default=0, description="Scoring runs published by this run (UI refetches on change)"
    )
    last_error: str | None = Field(default=None, description="User-safe failure message")
    stages: list[StageStatus] = Field(default_factory=list, description="Per-stage progress")


Runner = Callable[["RunContext"], Awaitable[None]]


class RunContext:
    """Handle given to the runner to report progress and honour pause/stop."""

    def __init__(self, controller: PipelineController) -> None:
        self._controller = controller

    def declare_stages(self, stages: list[tuple[str, str]]) -> None:
        """Declare the ordered ``(name, label)`` stages before any work starts."""
        self._controller._stages = [
            StageStatus(name=n, label=lbl, status="pending") for n, lbl in stages
        ]

    def _stage(self, name: str) -> StageStatus:
        for stage in self._controller._stages:
            if stage.name == name:
                return stage
        raise KeyError(name)

    def begin_stage(self, name: str, *, total: int = 0) -> None:
        """Mark ``name`` running with ``total`` items to process."""
        stage = self._stage(name)
        stage.status = "running"
        stage.total = total
        stage.done = 0
        self._controller._current_stage = name

    def advance(self, name: str, *, done: int, failed: int | None = None) -> None:
        """Record cumulative progress (``done`` items; ``failed`` of them failed)."""
        stage = self._stage(name)
        stage.done = done
        if failed is not None:
            stage.failed = failed

    def finish_stage(self, name: str) -> None:
        """Mark ``name`` done."""
        self._stage(name).status = "done"

    def skip_stage(self, name: str, reason: str = "") -> None:
        """Mark ``name`` skipped (e.g. an optional runtime is missing)."""
        self._stage(name).status = "skipped"
        if reason:
            self._controller._message = reason

    def fail_stage(self, name: str) -> None:
        """Mark ``name`` failed; the run itself continues with the next stage."""
        self._stage(name).status = "failed"

    def set_message(self, message: str) -> None:
        """Set the short progress message shown in the UI."""
        self._controller._message = message

    def note_publish(self) -> None:
        """Record that a new scoring run was published (UI refetches rankings)."""
        self._controller._published_runs += 1

    async def checkpoint(self) -> None:
        """Honour pending pause/stop requests; call between small batches.

        Raises:
            PipelineStopped: The run was stopped; the runner must not catch it.
        """
        await self._controller._checkpoint()


class PipelineController:
    """Owns the lifecycle of one background pipeline run at a time."""

    def __init__(self, runner: Runner) -> None:
        self._runner = runner
        self._state = PipelineState.IDLE
        self._task: asyncio.Task[None] | None = None
        self._resume_event = asyncio.Event()
        self._reset()

    def _reset(self) -> None:
        self._run_id: str | None = None
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._current_stage: str | None = None
        self._message = ""
        self._published_runs = 0
        self._last_error: str | None = None
        self._stages: list[StageStatus] = []
        self._frozen_progress: float | None = None

    def _progress(self) -> float:
        if self._frozen_progress is not None:
            return self._frozen_progress
        if self._state is PipelineState.COMPLETED:
            return 1.0
        if not self._stages:
            return 0.0
        total = 0.0
        for stage in self._stages:
            if stage.status in ("done", "skipped", "failed"):
                total += 1.0
            elif stage.total > 0:
                total += min(stage.done / stage.total, 1.0)
        return total / len(self._stages)

    def status(self) -> PipelineStatus:
        """A snapshot of the current state (safe to call at any time)."""
        return PipelineStatus(
            state=self._state,
            run_id=self._run_id,
            started_at=self._started_at,
            finished_at=self._finished_at,
            current_stage=self._current_stage,
            message=self._message,
            progress=self._progress(),
            published_runs=self._published_runs,
            last_error=self._last_error,
            stages=[stage.model_copy() for stage in self._stages],
        )

    def start(self) -> PipelineStatus:
        """Start a new run in the background.

        Raises:
            PipelineConflictError: A run is already active.
        """
        if self._state in ACTIVE_STATES:
            raise PipelineConflictError("A refresh is already in progress.")
        self._reset()
        self._run_id = f"pipeline-{uuid.uuid4().hex[:12]}"
        self._started_at = datetime.now(tz=UTC)
        self._state = PipelineState.RUNNING
        self._resume_event.set()
        self._task = asyncio.get_running_loop().create_task(self._run())
        self._task.add_done_callback(self._settle_if_cancelled_early)
        return self.status()

    def pause(self) -> PipelineStatus:
        """Request a pause; takes effect at the runner's next checkpoint.

        Raises:
            PipelineConflictError: The pipeline is not running.
        """
        if self._state is not PipelineState.RUNNING:
            raise PipelineConflictError("The refresh is not running.")
        self._resume_event.clear()
        self._state = PipelineState.PAUSING
        return self.status()

    def resume(self) -> PipelineStatus:
        """Resume a paused (or pausing) run.

        Raises:
            PipelineConflictError: The pipeline is neither paused nor pausing.
        """
        if self._state not in (PipelineState.PAUSED, PipelineState.PAUSING):
            raise PipelineConflictError("The refresh is not paused.")
        self._state = PipelineState.RUNNING
        self._resume_event.set()
        return self.status()

    def stop(self) -> PipelineStatus:
        """Request a stop; the run ends at the runner's next checkpoint.

        Raises:
            PipelineConflictError: No run is active, or a stop is already pending.
        """
        if self._state not in (
            PipelineState.RUNNING,
            PipelineState.PAUSING,
            PipelineState.PAUSED,
        ):
            raise PipelineConflictError("There is no refresh to stop.")
        self._frozen_progress = self._progress()
        self._state = PipelineState.STOPPING
        self._resume_event.set()  # wake a paused runner so it can exit
        if self._task is not None and not self._task.done():
            # Lanes may be inside a long download: cancel instead of waiting for a checkpoint.
            self._task.cancel()
        return self.status()

    def _settle_if_cancelled_early(self, task: asyncio.Task[None]) -> None:
        """Finish a run whose task was cancelled before ``_run`` ever executed."""
        if task.cancelled() and self._state is PipelineState.STOPPING:
            self._finish(PipelineState.STOPPED)

    async def _checkpoint(self) -> None:
        if self._state is PipelineState.STOPPING:
            raise PipelineStopped
        if self._state in (PipelineState.PAUSING, PipelineState.PAUSED):
            # Every concurrent task parks here, not just the first to arrive.
            self._state = PipelineState.PAUSED
            await self._resume_event.wait()
            if self._state is PipelineState.STOPPING:
                raise PipelineStopped

    async def _run(self) -> None:
        try:
            await self._runner(RunContext(self))
        except PipelineStopped:
            self._finish(PipelineState.STOPPED)
        except asyncio.CancelledError:
            if self._state is not PipelineState.STOPPING:
                raise
            self._finish(PipelineState.STOPPED)
        except Exception as exc:  # noqa: BLE001 - detail goes to the log, not the client
            logger.error("pipeline_failed", run_id=self._run_id, error=str(exc))
            self._last_error = GENERIC_FAILURE_MESSAGE
            self._finish(PipelineState.FAILED)
        else:
            self._finish(PipelineState.COMPLETED)

    def _finish(self, state: PipelineState) -> None:
        if state is PipelineState.STOPPED:
            for stage in self._stages:
                if stage.status in ("pending", "running"):
                    stage.status = "skipped"
        self._state = state
        self._finished_at = datetime.now(tz=UTC)
        self._current_stage = None
        logger.info("pipeline_finished", run_id=self._run_id, state=state.value)
