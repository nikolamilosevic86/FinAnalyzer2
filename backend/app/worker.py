"""Worker entry point: APScheduler running the job registry (P1.5).

Run as ``python -m app.worker`` (the compose worker service command).
Jobs run against the application engine; each run is audited in
``refresh_log`` by :func:`app.core.scheduler.run_job`.
"""

from __future__ import annotations

import asyncio

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.logging import configure_logging, get_logger
from app.core.scheduler import build_registry, run_job
from app.db.session import get_session_factory

logger = get_logger(__name__)


# APScheduler's CronTrigger.from_crontab takes the standard 5-field cron
# expression — our registry already uses that form, so this is a no-op
# kept as a single seam in case the schedule format ever changes.
def _to_apscheduler_cron(cron: str) -> str:
    """Return the cron expression in APScheduler's expected 5-field form."""
    fields = cron.split()
    if len(fields) != 5:
        message = f"cron expression must have 5 fields, got {len(fields)}: {cron!r}"
        raise ValueError(message)
    return cron


async def main() -> None:
    """Start the scheduler and run until cancelled."""
    configure_logging()
    registry = build_registry()
    scheduler = AsyncIOScheduler()
    session_factory = get_session_factory()

    for spec in registry.all_specs():
        trigger = CronTrigger.from_crontab(_to_apscheduler_cron(spec.cron))

        async def _run(job_name: str = spec.name) -> None:
            async with session_factory() as session:
                try:
                    await run_job(session, registry, job_name)
                except Exception as exc:  # noqa: BLE001 — logged in run_job
                    logger.error("scheduler_job_error", job=job_name, error=str(exc))

        scheduler.add_job(_run, trigger, id=spec.name, max_instances=1)
        logger.info("job_scheduled", job=spec.name, cron=spec.cron)

    scheduler.start()
    logger.info("worker_started", jobs=len(registry.all_specs()))
    try:
        await asyncio.Event().wait()  # run until cancelled
    finally:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    asyncio.run(main())
