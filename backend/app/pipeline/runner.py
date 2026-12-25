"""Pipeline runner: the ordered refresh stages behind "Refresh all data".

Stages (all scoped to the dashboard universe: S&P 500 + Euro Stoxx 50 + DAX):

1. ``universe`` — seeded only when no active company exists yet;
2. ``prices`` → 3. ``statements`` → 4. ``derived`` fundamentals;
   a provisional scoring run is published after ``derived`` so the dashboard
   fills in while news and sentiment are still loading;
5. ``news`` → 6. ``sentiment`` (FinBERT; skipped when the optional NLP
   runtime is missing) → 7. ``scoring`` (the final published run).

Work is split into small batches with a controller checkpoint between each,
so pause/stop respond within one batch. Per-ticker failures are counted and
isolated (design §4.3 error-as-data); they never abort the run.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company
from app.pipeline.controller import RunContext
from app.sync.derived_fundamentals import derive_fundamentals
from app.sync.fundamentals import StatementSource, sync_statements
from app.sync.news import sync_news
from app.sync.prices import sync_prices

logger = get_logger(__name__)

# Tickers handled per batch between pause/stop checkpoints.
DEFAULT_BATCH_SIZE = 25
# Safety bound on sentiment batches per run (each batch scores up to 500 items).
MAX_SENTIMENT_BATCHES = 200

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
JobFn = Callable[[AsyncSession], Awaitable[dict[str, Any]]]

STAGES: list[tuple[str, str]] = [
    ("universe", "Company universe"),
    ("prices", "Prices"),
    ("statements", "Financial statements"),
    ("derived", "Valuation ratios"),
    ("news", "News"),
    ("sentiment", "News sentiment"),
    ("scoring", "Scoring & ranking"),
]


@dataclass
class PipelineDeps:
    """External collaborators of the pipeline (injected; faked in tests)."""

    seed_universe: Callable[[AsyncSession], Awaitable[int]]
    price_provider: Any
    statement_sources: list[StatementSource]
    dividends_provider: Any
    news_provider: Any
    sentiment_job: JobFn
    scoring_job: JobFn
    batch_size: int = DEFAULT_BATCH_SIZE
    eu_tickers: set[str] = field(default_factory=set)


def _is_core_company() -> Any:
    return Company.active.is_(True) & (
        Company.is_sp500.is_(True) | Company.is_eurostoxx50.is_(True) | Company.is_dax.is_(True)
    )


async def _core_tickers(factory: SessionFactory) -> list[str]:
    async with factory() as session:
        rows = await session.execute(select(Company.ticker).where(_is_core_company()))
        return sorted(rows.scalars())


async def _core_count(factory: SessionFactory) -> int:
    async with factory() as session:
        count = await session.execute(
            select(func.count()).select_from(Company).where(_is_core_company())
        )
        return int(count.scalar_one())


def _batches(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


async def _publish_scoring(ctx: RunContext, factory: SessionFactory, deps: PipelineDeps) -> None:
    """Run scoring once; count it when a run was actually published."""
    async with factory() as session:
        result = await deps.scoring_job(session)
    if result.get("published"):
        ctx.note_publish()


def make_runner(
    factory: SessionFactory, deps: PipelineDeps
) -> Callable[[RunContext], Awaitable[None]]:
    """Build the pipeline coroutine for :class:`PipelineController`.

    Args:
        factory: Session factory; each batch uses its own short-lived session.
        deps: Providers and jobs.

    Returns:
        The runner callable receiving a :class:`RunContext`.
    """

    async def run(ctx: RunContext) -> None:
        ctx.declare_stages(STAGES)

        ctx.begin_stage("universe")
        ctx.set_message("Checking the company universe…")
        if await _core_count(factory) == 0:
            ctx.set_message("Building the company universe (first run)…")
            async with factory() as session:
                await deps.seed_universe(session)
            ctx.finish_stage("universe")
        else:
            ctx.skip_stage("universe")
        await ctx.checkpoint()

        tickers = await _core_tickers(factory)
        batches = _batches(tickers, deps.batch_size)

        await _run_batched(
            ctx, "prices", "Fetching prices", batches, len(tickers), factory, _prices(deps)
        )
        await _run_batched(
            ctx,
            "statements",
            "Loading financial statements",
            batches,
            len(tickers),
            factory,
            _statements(deps),
        )
        await _run_batched(
            ctx,
            "derived",
            "Deriving valuation ratios",
            batches,
            len(tickers),
            factory,
            _derived(deps),
        )

        ctx.set_message("Publishing a provisional ranking…")
        await _publish_scoring(ctx, factory, deps)
        await ctx.checkpoint()

        await _run_batched(
            ctx, "news", "Fetching news", batches, len(tickers), factory, _news(deps)
        )
        await _run_sentiment(ctx, factory, deps)

        ctx.begin_stage("scoring")
        ctx.set_message("Computing the final ranking…")
        await _publish_scoring(ctx, factory, deps)
        ctx.finish_stage("scoring")
        ctx.set_message("Done.")

    return run


BatchFn = Callable[[AsyncSession, list[str]], Awaitable[tuple[int, int]]]


async def _run_batched(
    ctx: RunContext,
    name: str,
    message: str,
    batches: list[list[str]],
    total: int,
    factory: SessionFactory,
    work: BatchFn,
) -> None:
    """Run ``work`` over every batch with a checkpoint between batches."""
    ctx.begin_stage(name, total=total)
    done = failed = 0
    for batch in batches:
        await ctx.checkpoint()
        ctx.set_message(f"{message} ({done}/{total})…")
        async with factory() as session:
            _ok, bad = await work(session, batch)
        done += len(batch)
        failed += bad
        ctx.advance(name, done=done, failed=failed)
    ctx.finish_stage(name)


def _prices(deps: PipelineDeps) -> BatchFn:
    async def work(session: AsyncSession, batch: list[str]) -> tuple[int, int]:
        result = await sync_prices(session, deps.price_provider, batch)
        return len(result.succeeded), len(result.failed)

    return work


def _statements(deps: PipelineDeps) -> BatchFn:
    async def work(session: AsyncSession, batch: list[str]) -> tuple[int, int]:
        result = await sync_statements(session, deps.statement_sources, batch)
        return len(result.succeeded), len(result.failed)

    return work


def _derived(deps: PipelineDeps) -> BatchFn:
    async def work(session: AsyncSession, batch: list[str]) -> tuple[int, int]:
        result = await derive_fundamentals(
            session, batch, dividends_provider=deps.dividends_provider
        )
        return len(result.succeeded) + len(result.skipped), len(result.failed)

    return work


def _news(deps: PipelineDeps) -> BatchFn:
    async def work(session: AsyncSession, batch: list[str]) -> tuple[int, int]:
        await sync_news(session, deps.news_provider, batch, eu_tickers=deps.eu_tickers)
        return len(batch), 0

    return work


async def _run_sentiment(ctx: RunContext, factory: SessionFactory, deps: PipelineDeps) -> None:
    """Score pending news in capped batches until the queue is drained."""
    ctx.begin_stage("sentiment")
    scored = failed = 0
    for _ in range(MAX_SENTIMENT_BATCHES):
        await ctx.checkpoint()
        ctx.set_message(f"Scoring news sentiment ({scored} headlines so far)…")
        async with factory() as session:
            result = await deps.sentiment_job(session)
        if result.get("error"):
            ctx.skip_stage("sentiment", f"Sentiment skipped: {result['error']}")
            return
        batch_scored = int(result.get("scored") or 0)
        scored += batch_scored
        failed += int(result.get("failed") or 0)
        ctx.advance("sentiment", done=scored, failed=failed)
        if batch_scored == 0:
            break
    ctx.finish_stage("sentiment")
