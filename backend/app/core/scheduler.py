"""Scheduler & job queue (P1.5, design §5.3).

A job registry maps job names to async callables with cron schedules; the
APScheduler wiring (``app/worker.py``) runs them against the Postgres
job store in production. Every run is audited in ``refresh_log`` — a
failed job records its error and never blocks the next schedule tick.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import RefreshLog

logger = get_logger(__name__)

# A job callable: receives a session, returns a detail dict for the log.
JobCallable = Callable[[AsyncSession], Awaitable[dict[str, Any]]]


class UnknownJobError(KeyError):
    """Raised when a job name is not in the registry."""


@dataclass(frozen=True)
class JobSpec:
    """One registered job: callable + cron schedule."""

    name: str
    callable: JobCallable
    cron: str


class JobRegistry:
    """Registry of named jobs with cron schedules."""

    def __init__(self) -> None:
        self._jobs: dict[str, JobSpec] = {}

    def register(self, name: str, callable_: JobCallable, *, cron: str) -> None:
        """Register a job under ``name`` with a cron expression."""
        self._jobs[name] = JobSpec(name=name, callable=callable_, cron=cron)

    def get(self, name: str) -> JobSpec | None:
        """Return the job spec for ``name``, or ``None``."""
        return self._jobs.get(name)

    def names(self) -> list[str]:
        """All registered job names."""
        return sorted(self._jobs)

    def all_specs(self) -> list[JobSpec]:
        """All registered job specs."""
        return list(self._jobs.values())


class RefreshLogRecorder:
    """Writes ``refresh_log`` audit rows for job runs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def start(self, job_name: str, universe_size: int | None = None) -> str:
        """Write the started row; returns the run_id."""
        run_id = f"{job_name}-{uuid.uuid4().hex[:12]}"
        self._session.add(
            RefreshLog(
                run_id=run_id,
                started_at=datetime.now(tz=UTC),
                universe_size=universe_size,
                per_pillar_status_json={"job": job_name, "status": "running"},
            )
        )
        await self._session.commit()
        return run_id

    async def finish(
        self, run_id: str, *, status: str, detail: dict[str, Any] | None = None
    ) -> None:
        """Complete the audit row with status and detail."""
        row = await self._session.get(RefreshLog, run_id)
        if row is None:
            return
        row.finished_at = datetime.now(tz=UTC)
        payload = dict(row.per_pillar_status_json or {})
        payload["status"] = status
        if detail:
            payload.update(detail)
        row.per_pillar_status_json = payload
        await self._session.commit()


async def run_job(
    session: AsyncSession, registry: JobRegistry, name: str, **kwargs: Any
) -> dict[str, Any]:
    """Run one registered job with refresh-log auditing.

    Args:
        session: Active async database session.
        registry: The job registry.
        name: The job name.
        **kwargs: Extra context (e.g. ``tickers``) passed to the job.

    Returns:
        The job's detail dict on success.

    Raises:
        UnknownJobError: The job name is not registered.
        Exception: Whatever the job raised (after the failure is logged).
    """
    spec = registry.get(name)
    if spec is None:
        raise UnknownJobError(name)
    recorder = RefreshLogRecorder(session)
    run_id = await recorder.start(name)
    try:
        detail = await spec.callable(session, **kwargs) if kwargs else await spec.callable(session)
    except Exception as exc:
        # A failed flush/commit leaves the session unusable until rolled back; without
        # this the audit write would raise and hide the job's real error.
        await session.rollback()
        await recorder.finish(run_id, status="failed", detail={"error": str(exc)})
        logger.error("job_failed", job=name, run_id=run_id, error=str(exc))
        raise
    await recorder.finish(run_id, status="ok", detail=detail or {})
    logger.info("job_completed", job=name, run_id=run_id)
    return detail or {}


def build_registry() -> JobRegistry:
    """Build the default registry covering the design §5.3 schedule.

    The job callables are wired to the sync services; provider chains are
    constructed lazily inside each job so the registry can be built in
    tests without credentials.
    """
    from app.jobs import (
        analyst_sync_job,
        bond_yield_sync_job,
        calendar_sync_job,
        canary_probe_job,
        derived_fundamentals_job,
        fundamentals_sync_job,
        fx_sync_job,
        ml_scoring_job,
        news_sync_eu_job,
        news_sync_us_job,
        price_sync_job,
        scoring_run_job,
        sentiment_scoring_job,
        statements_sync_job,
        universe_refresh_job,
    )

    registry = JobRegistry()
    for name, callable_, cron in (
        ("universe_refresh", universe_refresh_job, "0 6 * * 1"),
        ("price_sync", price_sync_job, "30 22 * * 1-5"),
        ("fundamentals_sync", fundamentals_sync_job, "0 23 * * 1-5"),
        ("statements_sync", statements_sync_job, "0 0 * * 1-6"),
        ("news_sync_us", news_sync_us_job, "0 * * * *"),
        ("news_sync_eu", news_sync_eu_job, "0 */4 * * *"),
        ("analyst_sync", analyst_sync_job, "15 23 * * 1-5"),
        ("calendar_sync", calendar_sync_job, "30 23 * * 1-5"),
        ("fx_sync", fx_sync_job, "45 22 * * 1-5"),
        ("bond_yield_sync", bond_yield_sync_job, "0 7 * * 5"),
        ("canary_probe", canary_probe_job, "*/15 * * * *"),
        # After prices (22:30) and yfinance fundamentals (23:00); fills the gaps.
        ("derived_fundamentals", derived_fundamentals_job, "20 23 * * 1-5"),
        # Shortly after the hourly news sync.
        ("sentiment_scoring", sentiment_scoring_job, "10 * * * *"),
        # Before the scoring run so the ML pillar reads fresh model outputs.
        ("ml_scoring", ml_scoring_job, "0 2 * * *"),
        # Job 7: after every nightly sync (statements finish after 00:00).
        ("scoring_run", scoring_run_job, "30 2 * * *"),
    ):
        registry.register(name, callable_, cron=cron)
    return registry
