"""Pipeline controller tests: state machine, pause/resume/stop, progress.

The controller runs one background pipeline at a time and exposes a
snapshot that the dashboard polls. These tests drive it with small fake
runners — no database or provider involved.
"""

from __future__ import annotations

import asyncio

import pytest
from app.pipeline.controller import (
    PipelineConflictError,
    PipelineController,
    PipelineState,
    RunContext,
)

_STAGES = [("prices", "Prices"), ("scoring", "Scoring")]


async def _wait_for(controller: PipelineController, state: PipelineState) -> None:
    for _ in range(200):
        if controller.status().state is state:
            return
        await asyncio.sleep(0.01)
    pytest.fail(f"never reached {state}; stuck in {controller.status().state}")


async def _quick_runner(ctx: RunContext) -> None:
    ctx.declare_stages(_STAGES)
    ctx.begin_stage("prices", total=2)
    await ctx.checkpoint()
    ctx.advance("prices", done=2)
    ctx.finish_stage("prices")
    ctx.begin_stage("scoring", total=1)
    ctx.advance("scoring", done=1)
    ctx.note_publish()
    ctx.finish_stage("scoring")


async def test_idle_controller_reports_idle_status() -> None:
    status = PipelineController(_quick_runner).status()

    assert status.state is PipelineState.IDLE
    assert status.run_id is None
    assert status.progress == 0.0


async def test_start_runs_pipeline_to_completion() -> None:
    controller = PipelineController(_quick_runner)

    started = controller.start()
    await _wait_for(controller, PipelineState.COMPLETED)
    final = controller.status()

    assert started.state is PipelineState.RUNNING
    assert started.run_id is not None
    assert final.progress == 1.0
    assert final.published_runs == 1
    assert final.finished_at is not None
    assert [stage.status for stage in final.stages] == ["done", "done"]


async def test_start_while_active_raises_conflict() -> None:
    gate = asyncio.Event()

    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        await gate.wait()

    controller = PipelineController(runner)
    controller.start()

    with pytest.raises(PipelineConflictError):
        controller.start()
    gate.set()
    await _wait_for(controller, PipelineState.COMPLETED)


async def test_can_start_again_after_completion() -> None:
    controller = PipelineController(_quick_runner)
    controller.start()
    await _wait_for(controller, PipelineState.COMPLETED)
    first = controller.status().run_id

    controller.start()
    await _wait_for(controller, PipelineState.COMPLETED)

    assert controller.status().run_id != first


async def test_pause_blocks_at_next_checkpoint_until_resumed() -> None:
    reached: list[int] = []
    release = asyncio.Event()

    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        for step in range(3):
            await ctx.checkpoint()
            reached.append(step)
            if step == 0:
                await release.wait()

    controller = PipelineController(runner)
    controller.start()
    await asyncio.sleep(0.02)
    assert controller.pause().state is PipelineState.PAUSING
    release.set()
    await _wait_for(controller, PipelineState.PAUSED)
    frozen = list(reached)
    await asyncio.sleep(0.05)

    assert reached == frozen == [0]
    assert controller.resume().state is PipelineState.RUNNING
    await _wait_for(controller, PipelineState.COMPLETED)
    assert reached == [0, 1, 2]


async def test_resume_before_checkpoint_cancels_pending_pause() -> None:
    release = asyncio.Event()

    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        await release.wait()
        await ctx.checkpoint()

    controller = PipelineController(runner)
    controller.start()
    await asyncio.sleep(0.02)
    controller.pause()
    controller.resume()
    release.set()

    await _wait_for(controller, PipelineState.COMPLETED)


async def test_stop_while_paused_ends_run_as_stopped() -> None:
    after_stop: list[str] = []

    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        ctx.begin_stage("prices", total=5)
        while True:
            await ctx.checkpoint()
            await asyncio.sleep(0.005)
            after_stop.append("tick")

    controller = PipelineController(runner)
    controller.start()
    await asyncio.sleep(0.02)
    controller.pause()
    await _wait_for(controller, PipelineState.PAUSED)

    assert controller.stop().state is PipelineState.STOPPING
    await _wait_for(controller, PipelineState.STOPPED)
    ticks = len(after_stop)
    await asyncio.sleep(0.03)

    assert len(after_stop) == ticks
    assert {stage.status for stage in controller.status().stages} <= {"done", "skipped"}


async def test_stop_while_running_ends_at_next_checkpoint() -> None:
    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        while True:
            await ctx.checkpoint()
            await asyncio.sleep(0.005)

    controller = PipelineController(runner)
    controller.start()
    await asyncio.sleep(0.02)
    controller.stop()

    await _wait_for(controller, PipelineState.STOPPED)


async def test_runner_error_marks_run_failed_with_generic_message() -> None:
    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        raise RuntimeError("postgres://user:secret@db/finanalyzer exploded")

    controller = PipelineController(runner)
    controller.start()
    await _wait_for(controller, PipelineState.FAILED)
    status = controller.status()

    assert status.last_error is not None
    assert "secret" not in status.last_error
    assert status.finished_at is not None


@pytest.mark.parametrize("action", ["pause", "resume", "stop"])
async def test_control_actions_on_idle_controller_raise_conflict(action: str) -> None:
    controller = PipelineController(_quick_runner)

    with pytest.raises(PipelineConflictError):
        getattr(controller, action)()


async def test_progress_is_the_mean_of_stage_completion() -> None:
    release = asyncio.Event()

    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        ctx.begin_stage("prices", total=4)
        ctx.advance("prices", done=2)
        await release.wait()

    controller = PipelineController(runner)
    controller.start()
    await asyncio.sleep(0.02)

    assert controller.status().progress == pytest.approx(0.25)
    release.set()
    await _wait_for(controller, PipelineState.COMPLETED)


async def test_pause_holds_every_concurrent_task_at_its_checkpoint() -> None:
    ticks = {"a": 0, "b": 0}

    async def worker(ctx: RunContext, key: str) -> None:
        while ticks[key] < 40:
            await ctx.checkpoint()
            ticks[key] += 1
            await asyncio.sleep(0.005)

    async def runner(ctx: RunContext) -> None:
        ctx.declare_stages(_STAGES)
        await asyncio.gather(worker(ctx, "a"), worker(ctx, "b"))

    controller = PipelineController(runner)
    controller.start()
    await asyncio.sleep(0.03)
    controller.pause()
    await _wait_for(controller, PipelineState.PAUSED)
    await asyncio.sleep(0.03)
    frozen = dict(ticks)
    await asyncio.sleep(0.06)

    assert ticks == frozen
    controller.resume()
    await _wait_for(controller, PipelineState.COMPLETED)


async def test_stop_before_the_task_first_runs_still_ends_stopped() -> None:
    """A task cancelled before its first step never enters ``_run``; state must not stick."""
    controller = PipelineController(_quick_runner)
    controller.start()

    controller.stop()

    await _wait_for(controller, PipelineState.STOPPED)
    controller.start()  # a new run is possible afterwards
    await _wait_for(controller, PipelineState.COMPLETED)
