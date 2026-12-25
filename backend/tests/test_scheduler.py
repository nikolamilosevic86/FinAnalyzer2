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
    assert "scoring_run" in registry.names()
    # The ML model trains after the nightly syncs and before the scoring run (02:30).
    assert registry.get("ml_scoring").cron == "0 2 * * *"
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


def test_scoring_run_scheduled_after_nightly_syncs() -> None:
    """Design §5.3 job 7: the scoring run follows the nightly syncs (prices 22:30,
    fundamentals 23:00, analysts 23:15, calendar 23:30, statements 00:00)."""
    registry = build_registry()
    spec = registry.get("scoring_run")
    assert spec is not None
    minute, hour, *_ = spec.cron.split()
    assert (int(hour), int(minute)) > (0, 0)  # after the 00:00 statements sync
    assert int(hour) < 6  # and before the 06:00 Monday universe refresh


def test_price_chain_falls_back_to_yahoo_chart() -> None:
    """Prices are never single-sourced: crumb-free chart API first, yfinance fallback."""
    from app.jobs import _price_chain

    names = [provider.name for provider in _price_chain()._providers]
    assert names == ["yahoo_chart", "yfinance"]


def test_derived_fundamentals_scheduled_between_price_sync_and_scoring() -> None:
    """Derived ratios need the evening close (22:30) and must land before scoring."""
    registry = build_registry()
    spec = registry.get("derived_fundamentals")
    assert spec is not None
    minute, hour, *_ = spec.cron.split()
    assert (22, 30) < (int(hour), int(minute)) <= (23, 59)


def test_sentiment_scoring_registered_after_hourly_news_sync() -> None:
    """New headlines (hourly at :00) are scored shortly after they are ingested."""
    registry = build_registry()
    spec = registry.get("sentiment_scoring")
    assert spec is not None
    minute, hour, *_ = spec.cron.split()
    assert hour == "*"
    assert 0 < int(minute) < 60


def test_news_chain_falls_back_to_yahoo_news_without_finnhub_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """News is never single-sourced: Yahoo search/RSS comes before the yfinance library."""
    from app.jobs import _news_chain

    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    names = [provider.name for provider in _news_chain()._providers]
    assert names == ["yahoo_news", "yfinance"]


def test_analyst_chain_includes_the_keyless_yahoo_quote_source() -> None:
    from app.jobs import _analyst_chain

    names = [provider.name for provider in _analyst_chain()._providers]

    assert "yahoo_quote" in names
    assert names.index("yahoo_quote") < names.index("yfinance")


def test_nightly_statement_sync_falls_back_to_yahoo_statements() -> None:
    """yfinance has no statements endpoint; Yahoo timeseries covers Europe and EDGAR gaps."""
    from app.jobs import _statement_sources

    assert [source.name for source in _statement_sources()] == ["edgar", "yahoo_statements"]


async def test_canary_results_are_persisted_as_provider_health(
    db_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import jobs
    from app.db.models import ProviderHealth
    from app.ingestion.contract import ContractResult
    from sqlalchemy import select

    async def fake_run(self: Any) -> list[ContractResult]:
        return [
            ContractResult("yfinance", "prices", "schema", True, "ok"),
            ContractResult("yfinance", "prices", "freshness", False, "stale"),
        ]

    monkeypatch.setattr(jobs.ContractSuite, "run", fake_run)

    await jobs.canary_probe_job(db_session)
    await jobs.canary_probe_job(db_session)

    row = (await db_session.execute(select(ProviderHealth))).scalar_one()
    assert (row.provider, row.domain) == ("yfinance", "prices")
    assert row.consecutive_failures == 2
    assert row.status == "degraded"
    assert row.last_failure_at is not None


async def test_a_job_that_breaks_the_session_is_still_recorded_as_failed(
    db_session: AsyncSession,
) -> None:
    """A failed flush leaves the session needing a rollback; the audit row must still close."""
    from app.core.scheduler import JobRegistry, run_job
    from app.db.models import Company

    async def broken(session: AsyncSession) -> dict[str, Any]:
        session.add(Company(ticker="DUP", name="a", currency="USD"))
        session.add(Company(ticker="DUP", name="b", currency="USD"))
        await session.flush()
        return {}

    registry = JobRegistry()
    registry.register("broken", broken, cron="0 0 * * *")

    with pytest.raises(Exception) as raised:
        await run_job(db_session, registry, "broken")

    assert "PendingRollback" not in type(raised.value).__name__
    row = (await db_session.execute(select(RefreshLog))).scalar_one()
    assert row.finished_at is not None
    assert (row.per_pillar_status_json or {}).get("status") == "failed"
