"""Scheduler & job-queue tests (P1.5).

The scheduler registers all sync jobs (design §5.3 schedule), records
failures in ``refresh_log``, and canary probes open circuit breakers on
repeated provider failures.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from app.core.scheduler import (
    JobRegistry,
    RefreshLogRecorder,
    build_registry,
    run_job,
)
from app.db.models import RefreshLog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class FlakyJob:
    """A job callable that fails on demand."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, session: AsyncSession) -> dict[str, Any]:
        self.calls += 1
        if self.calls >= 2:
            raise RuntimeError("upstream exploded")
        return {"rows": 10}


async def test_job_registered_and_runnable(db_session: AsyncSession) -> None:
    """A registered job can be fetched by name and executed."""
    registry = JobRegistry()
    job = FlakyJob()
    registry.register("price_sync", job, cron="30 22 * * 1-5")

    fetched = registry.get("price_sync")
    assert fetched is not None
    result = await run_job(db_session, registry, "price_sync")
    assert result["rows"] == 10
    assert job.calls == 1


async def test_job_failure_recorded_in_refresh_log(db_session: AsyncSession) -> None:
    """A failing job writes a refresh_log row with the error status."""
    registry = JobRegistry()
    job = FlakyJob()
    registry.register("price_sync", job, cron="30 22 * * 1-5")

    await run_job(db_session, registry, "price_sync")  # ok
    with pytest.raises(RuntimeError, match="upstream exploded"):
        await run_job(db_session, registry, "price_sync")  # fails

    rows = (await db_session.execute(select(RefreshLog))).scalars().all()
    assert len(rows) == 2
    statuses = {row.per_pillar_status_json["status"] for row in rows}
    assert statuses == {"ok", "failed"}
    failed_row = next(row for row in rows if row.per_pillar_status_json["status"] == "failed")
    assert "upstream exploded" in failed_row.per_pillar_status_json["error"]


async def test_unknown_job_raises(db_session: AsyncSession) -> None:
    """Running an unregistered job raises a typed error."""
    registry = JobRegistry()
    from app.core.scheduler import UnknownJobError

    with pytest.raises(UnknownJobError):
        await run_job(db_session, registry, "nope")


async def test_registry_covers_design_schedule() -> None:
    """The default registry covers the design §5.3 job set."""
    registry = build_registry()
    expected = {
        "universe_refresh",
        "price_sync",
        "fundamentals_sync",
        "statements_sync",
        "news_sync_us",
        "news_sync_eu",
        "analyst_sync",
        "calendar_sync",
        "fx_sync",
        "bond_yield_sync",
        "canary_probe",
    }
    assert expected <= set(registry.names())
    # US news hourly, EU news 4-hourly (§5.1.5).
    assert registry.get("news_sync_us").cron == "0 * * * *"
    assert registry.get("news_sync_eu").cron == "0 */4 * * *"


async def test_refresh_log_recorder_writes_rows(db_session: AsyncSession) -> None:
    """The recorder writes started/finished audit rows."""
    recorder = RefreshLogRecorder(db_session)
    run_id = await recorder.start("price_sync", universe_size=3100)
    await recorder.finish(run_id, status="ok", detail={"rows": 100})

    row = await db_session.get(RefreshLog, run_id)
    assert row is not None
    assert row.universe_size == 3100
    assert row.finished_at is not None
    assert row.per_pillar_status_json["status"] == "ok"


async def test_refresh_log_run_id_unique_and_timestamped(db_session: AsyncSession) -> None:
    """Run IDs are unique and carry the job name + timestamp."""
    recorder = RefreshLogRecorder(db_session)
    run_id_1 = await recorder.start("price_sync")
    run_id_2 = await recorder.start("price_sync")

    assert run_id_1 != run_id_2
    row = await db_session.get(RefreshLog, run_id_1)
    assert row is not None
    started = row.started_at
    if started.tzinfo is None:  # SQLite returns naive UTC datetimes
        started = started.replace(tzinfo=UTC)
    assert started <= datetime.now(tz=UTC)
