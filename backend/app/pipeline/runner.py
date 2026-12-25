"""Pipeline runner: concurrent, streaming refresh lanes behind "Refresh all data".

Scope: S&P 500 + Euro Stoxx 50 + DAX. After the universe check, independent
*lanes* run concurrently so slow network I/O overlaps and data lands in the
database (and therefore on the dashboard) as soon as each batch is downloaded:

- **prices** — Yahoo chart (yfinance fallback), appears on the dashboard first;
- **statements** — EDGAR for US names with Yahoo as fallback (foreign filers,
  no coverage), Yahoo for European names;
- **derived** — valuation ratios per batch as soon as that batch's prices and
  statements are stored, plus periodic interim scoring runs;
- **news** → **sentiment** — headlines, scored while later batches download;
- **history** — the ML model's clean training history (monthly prices back to the
  listing, split events, first-reported SEC facts). An "ML model" run refreshes it
  for every ticker; a full refresh only for tickers whose history is missing or
  ends before last month (new splits and completed months).

Each lane fetches a batch concurrently (bounded, with exponential-backoff
retries for transient errors — see :mod:`app.sync.prefetch`), then writes it in
one short DB transaction. Tickers that failed transiently are retried once at
the end of their lane; "no data" answers are final. A crashing lane is marked
failed and never takes the run down. Pause/stop are honoured between batches in
every lane. All database work is serialised by one lock; only the network I/O
is concurrent.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company, PriceDaily
from app.ml.history import (
    stale_history_tickers,
    store_first_reported_facts,
    store_monthly_history,
)
from app.pipeline.controller import PipelineStopped, RunContext
from app.sync.derived_fundamentals import derive_fundamentals
from app.sync.domains import sync_analyst_data
from app.sync.fundamentals import sync_statements
from app.sync.news import sync_news
from app.sync.prefetch import CachedSource, fetch_with_retry, is_transient, prefetch
from app.sync.prices import sync_prices
from app.universe import load_scope, scope_filter, scope_tickers

logger = get_logger(__name__)

# Tickers handled per batch between pause/stop checkpoints and DB commits.
DEFAULT_BATCH_SIZE = 25
# Safety bound on sentiment batches per drain (each batch scores up to 500 items).
MAX_SENTIMENT_BATCHES = 200
# Interim scoring: after the first derived batch, then every N derived batches.
DEFAULT_SCORE_EVERY_BATCHES = 4

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
JobFn = Callable[[AsyncSession], Awaitable[dict[str, Any]]]

STAGES: list[tuple[str, str]] = [
    ("universe", "Company universe"),
    ("prices", "Prices"),
    ("statements", "Financial statements"),
    ("derived", "Valuation ratios"),
    ("analysts", "Analyst ratings"),
    ("news", "News"),
    ("sentiment", "News sentiment"),
    ("history", "ML training history"),
    ("ml", "ML model"),
    ("scoring", "Scoring & ranking"),
]

# Stages of the "ML model" run: only the data the model trains on, then the model.
ML_STAGE_NAMES = ("universe", "prices", "statements", "derived", "history", "ml", "scoring")
ML_STAGES: list[tuple[str, str]] = [stage for stage in STAGES if stage[0] in ML_STAGE_NAMES]
RunScope = Literal["full", "ml"]

# A ticker whose oldest stored bar is at least this old already has its backfill.
DEEP_HISTORY_DAYS = 2000
BACKFILL_PERIOD = "10y"
DAILY_PERIOD = "1y"

_EDGAR = "edgar"
_YAHOO_STATEMENTS = "yahoo_statements"


@dataclass
class PipelineDeps:
    """External collaborators and tuning of the pipeline (injected; faked in tests)."""

    seed_universe: Callable[[AsyncSession], Awaitable[int]]
    price_provider: Any
    us_statement_provider: Any
    eu_statement_provider: Any
    dividends_provider: Any
    news_provider: Any
    sentiment_job: JobFn
    scoring_job: JobFn
    analyst_provider: Any | None = None
    quotes_provider: Any | None = None
    ml_job: JobFn | None = None
    # ML training history (monthly prices + splits, first-reported SEC facts).
    history_chart: Any | None = None
    history_edgar: Any | None = None
    batch_size: int = DEFAULT_BATCH_SIZE
    eu_tickers: set[str] = field(default_factory=set)
    prices_concurrency: int = 8
    statements_concurrency: int = 8
    news_concurrency: int = 4
    base_delay: float = 1.0
    retry_delay: float = 5.0
    score_every_batches: int = DEFAULT_SCORE_EVERY_BATCHES


@dataclass
class _Shared:
    """State shared by the lanes of one run."""

    ctx: RunContext
    factory: SessionFactory
    deps: PipelineDeps
    db: asyncio.Lock = field(default_factory=asyncio.Lock)
    counts: dict[str, tuple[int, int]] = field(default_factory=dict)
    eu: set[str] = field(default_factory=set)
    late: set[str] = field(default_factory=set)
    derive_failed: set[str] = field(default_factory=set)
    deep: set[str] = field(default_factory=set)

    def progress(self, name: str, done: int, total: int, failed: int) -> None:
        """Record stage progress and refresh the human-readable summary."""
        self.ctx.advance(name, done=done, failed=failed)
        self.counts[name] = (done, total)
        labels = dict(STAGES)
        running = [
            f"{labels[stage]} {finished}/{expected}"
            for stage, (finished, expected) in self.counts.items()
            if expected and finished < expected
        ]
        self.ctx.set_message(" · ".join(running) if running else "Finishing up…")

    async def with_session(self, work: Callable[[AsyncSession], Awaitable[Any]]) -> Any:
        """Run ``work`` in a short-lived session while holding the DB lock."""
        async with self.db, self.factory() as session:
            return await work(session)


def _batches(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


async def _scope_tickers(shared: _Shared) -> list[str]:
    """Tickers of the user's analysis scope (core index members, or every active company)."""

    async def work(session: AsyncSession) -> list[str]:
        return await scope_tickers(session, await load_scope(session))

    result: list[str] = await shared.with_session(work)
    return result


async def _needs_seed(shared: _Shared, *, need_entry_dates: bool = False) -> bool:
    """True when no index member exists yet (the universe was never seeded).

    With ``need_entry_dates`` (ML runs), also when no S&P 500 member has its entry date:
    the point-in-time training population would otherwise be empty after an upgrade.
    """

    async def work(session: AsyncSession) -> bool:
        core = await session.scalar(
            select(func.count()).select_from(Company).where(scope_filter("core"))
        )
        if not core:
            return True
        if not need_entry_dates:
            return False
        dated = await session.scalar(
            select(func.count())
            .select_from(Company)
            .where(Company.is_sp500.is_(True), Company.sp500_added.is_not(None))
        )
        return not dated

    result: bool = await shared.with_session(work)
    return result


async def _europe_tickers(shared: _Shared) -> set[str]:
    async def work(session: AsyncSession) -> set[str]:
        rows = await session.execute(
            select(Company.ticker).where(
                Company.is_eurostoxx50.is_(True) | Company.is_dax.is_(True)
            )
        )
        return set(rows.scalars())

    found: set[str] = await shared.with_session(work)
    return found | shared.deps.eu_tickers


async def _deep_history_tickers(shared: _Shared) -> set[str]:
    """Tickers whose stored price history already reaches back far enough."""
    cutoff = date.today() - timedelta(days=DEEP_HISTORY_DAYS)

    async def work(session: AsyncSession) -> set[str]:
        rows = await session.execute(
            select(PriceDaily.ticker)
            .group_by(PriceDaily.ticker)
            .having(func.min(PriceDaily.date) <= cutoff)
        )
        return set(rows.scalars())

    found: set[str] = await shared.with_session(work)
    return found


def _prices_fetch(shared: _Shared) -> FetchFn:
    """Daily update for companies with deep history, a 10-year backfill for the rest."""
    provider = shared.deps.price_provider

    async def fetch(ticker: str) -> Any:
        period = DAILY_PERIOD if ticker in shared.deep else BACKFILL_PERIOD
        return await provider.get_prices(ticker, period)

    return fetch


FetchFn = Callable[[str], Awaitable[Any]]
ApplyFn = Callable[[AsyncSession, list[str], dict[str, Any]], Awaitable[tuple[int, int]]]


async def _store(
    shared: _Shared, apply: ApplyFn, batch: list[str], results: dict[str, Any]
) -> tuple[int, int]:
    """Write one downloaded batch in a single short transaction."""

    async def work(session: AsyncSession) -> tuple[int, int]:
        return await apply(session, batch, results)

    stored: tuple[int, int] = await shared.with_session(work)
    return stored


async def _fetch_lane(  # noqa: PLR0913 - one cohesive lane description
    shared: _Shared,
    name: str,
    tickers: list[str],
    *,
    fetch: FetchFn,
    apply: ApplyFn,
    concurrency: int,
    attempts: int,
    batch_done: Callable[[int, list[str]], Awaitable[None]] | None = None,
) -> None:
    """Download → store → report, batch by batch, then retry transient failures once."""
    deps, ctx = shared.deps, shared.ctx
    batches = _batches(tickers, deps.batch_size)
    total = len(tickers)
    ctx.begin_stage(name, total=total)
    done = failed = 0
    retry: list[str] = []
    for index, batch in enumerate(batches):
        await ctx.checkpoint()
        results = await prefetch(
            fetch, batch, concurrency=concurrency, attempts=attempts, base_delay=deps.base_delay
        )
        try:
            _ok, bad = await _store(shared, apply, batch, results)
        except (PipelineStopped, asyncio.CancelledError):
            raise
        except Exception as exc:  # noqa: BLE001 - a bad write loses one batch, not the lane
            logger.error("pipeline_batch_store_failed", lane=name, size=len(batch), error=str(exc))
            _ok, bad = 0, len(batch)
            # Re-download and re-store the downloaded tickers once at the end of the lane.
            retry.extend(t for t in batch if not isinstance(results[t], Exception))
        else:
            retry.extend(ticker for ticker in batch if is_transient(results[ticker]))
        done += len(batch)
        failed += bad
        shared.progress(name, done, total, failed)
        if batch_done is not None:
            await batch_done(index, batch)
    if retry:
        await ctx.checkpoint()
        await asyncio.sleep(deps.retry_delay)
        results = await prefetch(
            fetch, retry, concurrency=concurrency, attempts=attempts, base_delay=deps.base_delay
        )
        try:
            recovered, _bad = await _store(shared, apply, retry, results)
        except (PipelineStopped, asyncio.CancelledError):
            raise
        except Exception as exc:  # noqa: BLE001 - the retry is best-effort
            logger.error("pipeline_retry_store_failed", lane=name, size=len(retry), error=str(exc))
            recovered = 0
        failed = max(0, failed - recovered)
        shared.late.update(ticker for ticker in retry if not isinstance(results[ticker], Exception))
        shared.progress(name, done, total, failed)
    ctx.finish_stage(name)


def _prices_apply(deps: PipelineDeps) -> ApplyFn:
    async def apply(
        session: AsyncSession, batch: list[str], results: dict[str, Any]
    ) -> tuple[int, int]:
        result = await sync_prices(session, CachedSource("prefetched", results), batch)
        return len(result.succeeded), len(result.failed)

    return apply


def _statements_fetch(shared: _Shared) -> FetchFn:
    """EDGAR (with retries) → Yahoo fallback for US names; Yahoo only for Europe."""
    deps = shared.deps

    async def fetch(ticker: str) -> Any:
        if ticker not in shared.eu:
            outcome = await fetch_with_retry(
                deps.us_statement_provider.get_statements,
                ticker,
                attempts=3,
                base_delay=deps.base_delay,
                sleep=asyncio.sleep,
            )
            if not isinstance(outcome, Exception):
                return (_EDGAR, outcome)
        outcome = await fetch_with_retry(
            deps.eu_statement_provider.get_statements,
            ticker,
            attempts=3,
            base_delay=deps.base_delay,
            sleep=asyncio.sleep,
        )
        if isinstance(outcome, Exception):
            raise outcome
        return (_YAHOO_STATEMENTS, outcome)

    return fetch


def _statements_apply() -> ApplyFn:
    async def apply(
        session: AsyncSession, batch: list[str], results: dict[str, Any]
    ) -> tuple[int, int]:
        by_source: dict[str, dict[str, Any]] = {_EDGAR: {}, _YAHOO_STATEMENTS: {}}
        for ticker, outcome in results.items():
            if isinstance(outcome, Exception):
                by_source[_YAHOO_STATEMENTS][ticker] = outcome
            else:
                source, rows = outcome
                by_source[source][ticker] = rows
        sources = [
            CachedSource(_EDGAR, by_source[_EDGAR], rank=0),
            CachedSource(_YAHOO_STATEMENTS, by_source[_YAHOO_STATEMENTS], rank=1),
        ]
        result = await sync_statements(session, sources, batch)  # type: ignore[arg-type]
        return len(result.succeeded), len(result.failed)

    return apply


def _analysts_apply(provider: Any) -> ApplyFn:
    async def apply(
        session: AsyncSession, batch: list[str], results: dict[str, Any]
    ) -> tuple[int, int]:
        await sync_analyst_data(session, CachedSource(provider.name, results), batch)
        # "No analyst coverage" is an answer; only outages count as failures.
        bad = sum(1 for ticker in batch if is_transient(results[ticker]))
        return len(batch) - bad, bad

    return apply


def _news_apply(shared: _Shared) -> ApplyFn:
    async def apply(
        session: AsyncSession, batch: list[str], results: dict[str, Any]
    ) -> tuple[int, int]:
        await sync_news(session, CachedSource("prefetched", results), batch, eu_tickers=shared.eu)
        bad = sum(1 for ticker in batch if is_transient(results[ticker]))
        return len(batch) - bad, bad

    return apply


async def _derive_batch(shared: _Shared, batch: list[str]) -> None:
    """Fetch dividends concurrently, then derive ratios for ``batch`` in one transaction."""
    deps = shared.deps
    dividends_task = asyncio.ensure_future(
        prefetch(
            deps.dividends_provider.get_dividends,
            batch,
            concurrency=deps.prices_concurrency,
            attempts=2,
            base_delay=deps.base_delay,
        )
    )
    quotes: CachedSource | None = None
    try:
        if deps.quotes_provider is not None:
            quotes = CachedSource(
                "prefetched",
                await prefetch(
                    deps.quotes_provider.get_quote,
                    batch,
                    concurrency=deps.news_concurrency,
                    attempts=2,
                    base_delay=deps.base_delay,
                ),
            )
        source = CachedSource("prefetched", await dividends_task)
    except BaseException:
        dividends_task.cancel()
        await asyncio.gather(dividends_task, return_exceptions=True)
        raise

    async def work(session: AsyncSession) -> Any:
        return await derive_fundamentals(
            session, batch, dividends_provider=source, quotes_provider=quotes
        )

    result = await shared.with_session(work)
    shared.derive_failed.difference_update(batch)
    shared.derive_failed.update(result.failed)


async def _score(shared: _Shared) -> None:
    async def work(session: AsyncSession) -> dict[str, Any]:
        return await shared.deps.scoring_job(session)

    result = await shared.with_session(work)
    if result.get("published"):
        shared.ctx.note_publish()


async def _score_best_effort(shared: _Shared) -> None:
    """An interim ranking is a nicety: a failure must not abort the lane that feeds it."""
    try:
        await _score(shared)
    except (PipelineStopped, asyncio.CancelledError):
        raise
    except Exception as exc:  # noqa: BLE001 - the final scoring run reports real failures
        logger.error("pipeline_interim_scoring_failed", error=str(exc))


async def _derived_lane(
    shared: _Shared,
    tickers: list[str],
    ready: dict[str, list[asyncio.Event]],
    *,
    interim_scoring: bool = True,
) -> None:
    """Derive ratios per batch once that batch's prices and statements are stored."""
    deps, ctx = shared.deps, shared.ctx
    batches = _batches(tickers, deps.batch_size)
    ctx.begin_stage("derived", total=len(tickers))
    done = 0
    for index, batch in enumerate(batches):
        await ready["prices"][index].wait()
        await ready["statements"][index].wait()
        await ctx.checkpoint()
        await _derive_batch(shared, batch)
        done += len(batch)
        shared.progress("derived", done, len(tickers), len(shared.derive_failed))
        if interim_scoring and (index == 0 or (index + 1) % deps.score_every_batches == 0):
            await _score_best_effort(shared)
    ctx.finish_stage("derived")


async def _history_targets(shared: _Shared, tickers: list[str], *, refresh_all: bool) -> list[str]:
    """Tickers whose ML history to download: all, or those missing or older than last month."""
    if refresh_all:
        return tickers

    async def work(session: AsyncSession) -> list[str]:
        return await stale_history_tickers(session, tickers)

    stale: list[str] = await shared.with_session(work)
    return stale


def _history_fetch(shared: _Shared) -> FetchFn:
    """Monthly price history (+ first-reported SEC facts for US names) for one ticker."""
    chart, edgar = shared.deps.history_chart, shared.deps.history_edgar
    assert chart is not None and edgar is not None  # noqa: S101 - checked by the lane
    deps = shared.deps

    async def fetch(ticker: str) -> Any:
        history = await fetch_with_retry(
            chart.get_monthly_history,
            ticker,
            attempts=3,
            base_delay=deps.base_delay,
            sleep=asyncio.sleep,
        )
        facts: Any = None
        if ticker not in shared.eu:
            facts = await fetch_with_retry(
                edgar.get_first_reported_facts,
                ticker,
                attempts=3,
                base_delay=deps.base_delay,
                sleep=asyncio.sleep,
            )
        if isinstance(history, Exception) and (facts is None or isinstance(facts, Exception)):
            raise history
        return (history, facts)

    return fetch


def _history_apply() -> ApplyFn:
    async def apply(
        session: AsyncSession, batch: list[str], results: dict[str, Any]
    ) -> tuple[int, int]:
        ok = bad = 0
        for ticker in batch:
            outcome = results.get(ticker)
            if isinstance(outcome, Exception) or outcome is None:
                bad += 1
                continue
            history, facts = outcome
            if not isinstance(history, Exception):
                await store_monthly_history(session, ticker, history)
            if facts is not None and not isinstance(facts, Exception):
                await store_first_reported_facts(session, ticker, facts)
            ok += 1
        await session.commit()
        return ok, bad

    return apply


async def _history_lane(shared: _Shared, tickers: list[str], *, refresh_all: bool) -> None:
    """Download the ML training history (all tickers for an ML run, missing ones otherwise)."""
    deps, ctx = shared.deps, shared.ctx
    if deps.history_chart is None or deps.history_edgar is None:
        ctx.skip_stage("history", "ML history providers not configured")
        return
    targets = await _history_targets(shared, tickers, refresh_all=refresh_all)
    if not targets:
        ctx.skip_stage("history", "ML training history already downloaded")
        return
    await _fetch_lane(
        shared,
        "history",
        targets,
        fetch=_history_fetch(shared),
        apply=_history_apply(),
        concurrency=deps.statements_concurrency,
        attempts=1,
    )


async def _ml_stage(shared: _Shared) -> None:
    """Train/apply the ML model before the final scoring; never fatal."""
    ctx, job = shared.ctx, shared.deps.ml_job
    if job is None:
        ctx.skip_stage("ml", "ML model not configured")
        return
    ctx.begin_stage("ml")
    ctx.set_message("Training the ML model…")
    try:
        async with shared.factory() as session:
            result = await job(session)
    except (PipelineStopped, asyncio.CancelledError):
        raise
    except Exception as exc:  # noqa: BLE001 - the ML pillar is optional, scoring goes on
        logger.error("pipeline_ml_failed", error=str(exc))
        ctx.fail_stage("ml")
        return
    if result.get("status") in ("ok", "below_gate"):
        ctx.finish_stage("ml")
        if result.get("reason"):
            ctx.set_message(f"ML model trained: {result['reason']}")
    else:
        ctx.skip_stage("ml", f"ML skipped: {result.get('reason') or 'not enough data'}")


async def _sentiment_lane(shared: _Shared, signals: asyncio.Queue[bool]) -> None:
    """Score pending headlines whenever a news batch lands; drain the queue at the end."""
    ctx = shared.ctx
    ctx.begin_stage("sentiment")
    scored = failed = 0
    skipped = False
    while True:
        last = await signals.get()
        if skipped:
            if last:
                break
            continue
        await ctx.checkpoint()
        for _ in range(MAX_SENTIMENT_BATCHES):
            # Model inference is slow: use its own session, never the shared DB lock,
            # so downloads/writes in the other lanes are not blocked meanwhile.
            async with shared.factory() as session:
                result = await shared.deps.sentiment_job(session)
            if result.get("error"):
                ctx.skip_stage("sentiment", f"Sentiment skipped: {result['error']}")
                skipped = True
                break
            batch_scored = int(result.get("scored") or 0)
            scored += batch_scored
            failed += int(result.get("failed") or 0)
            shared.ctx.advance("sentiment", done=scored, failed=failed)
            if batch_scored == 0:
                break
            await ctx.checkpoint()
        if last:
            break
    if not skipped:
        ctx.finish_stage("sentiment")


async def _noop() -> None:
    return None


async def _guarded(shared: _Shared, name: str, body: Awaitable[None], release: list[Any]) -> None:
    """Run one lane; a crash marks only that stage failed. Always unblocks dependants."""
    try:
        await body
    except (PipelineStopped, asyncio.CancelledError):
        raise
    except Exception as exc:  # noqa: BLE001 - isolate lane failures, details to the log
        logger.error("pipeline_lane_failed", lane=name, error=str(exc))
        shared.ctx.fail_stage(name)
    finally:
        for event in release:
            event.set()


async def _run_lanes(lanes: list[Awaitable[None]]) -> None:
    """Run lanes concurrently; on stop/cancel, cancel siblings and re-raise the stop."""
    tasks = [asyncio.ensure_future(lane) for lane in lanes]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        stopped = next((o for o in outcomes if isinstance(o, PipelineStopped)), None)
        if stopped is not None:
            raise stopped from None
        raise


def make_runner(
    factory: SessionFactory, deps: PipelineDeps, *, scope: RunScope = "full"
) -> Callable[[RunContext], Awaitable[None]]:
    """Build the pipeline coroutine for :class:`PipelineController`.

    Args:
        factory: Session factory; every database block uses its own short session.
        deps: Providers, jobs and tuning.
        scope: ``"full"`` runs every lane; ``"ml"`` downloads only what the ML
            model trains on (prices, statements, valuation ratios), trains the
            model, then publishes one ranking.

    Returns:
        The runner callable receiving a :class:`RunContext`.
    """

    async def run(ctx: RunContext) -> None:
        shared = _Shared(ctx=ctx, factory=factory, deps=deps)
        ctx.declare_stages(ML_STAGES if scope == "ml" else STAGES)

        ctx.begin_stage("universe")
        ctx.set_message("Checking the company universe…")
        if await _needs_seed(shared, need_entry_dates=scope == "ml"):
            ctx.set_message("Building the company universe (first run)…")
            await shared.with_session(deps.seed_universe)
            ctx.finish_stage("universe")
        else:
            ctx.skip_stage("universe")
        await ctx.checkpoint()

        tickers = await _scope_tickers(shared)
        shared.eu = await _europe_tickers(shared)
        shared.deep = await _deep_history_tickers(shared)
        # One ordering for every lane keeps batch i comparable across lanes
        # (derived waits for batch i of prices *and* statements). US names first:
        # they have the richest data, so the first ranking is useful early.
        tickers = sorted(tickers, key=lambda t: (t in shared.eu, t))
        batch_count = len(_batches(tickers, deps.batch_size))
        ready = {
            lane: [asyncio.Event() for _ in range(batch_count)] for lane in ("prices", "statements")
        }

        def signal(lane: str) -> Callable[[int, list[str]], Awaitable[None]]:
            async def mark(index: int, _batch: list[str]) -> None:
                ready[lane][index].set()

            return mark

        news_signals: asyncio.Queue[bool] = asyncio.Queue()

        async def news_batch_done(index: int, _batch: list[str]) -> None:
            news_signals.put_nowait(index == batch_count - 1)

        async def finish_news_signal() -> None:
            news_signals.put_nowait(True)

        prices = _fetch_lane(
            shared,
            "prices",
            tickers,
            fetch=_prices_fetch(shared),
            apply=_prices_apply(deps),
            concurrency=deps.prices_concurrency,
            attempts=3,
            batch_done=signal("prices"),
        )
        statements = _fetch_lane(
            shared,
            "statements",
            tickers,
            fetch=_statements_fetch(shared),
            apply=_statements_apply(),
            concurrency=deps.statements_concurrency,
            attempts=1,
            batch_done=signal("statements"),
        )
        lanes: list[Awaitable[None]] = [
            _guarded(shared, "prices", prices, ready["prices"]),
            _guarded(
                shared, "history", _history_lane(shared, tickers, refresh_all=scope == "ml"), []
            ),
            _guarded(shared, "statements", statements, ready["statements"]),
            _guarded(
                shared,
                "derived",
                _derived_lane(shared, tickers, ready, interim_scoring=scope == "full"),
                [],
            ),
        ]
        if scope == "full":
            news = _fetch_lane(
                shared,
                "news",
                tickers,
                fetch=deps.news_provider.get_news,
                apply=_news_apply(shared),
                concurrency=deps.news_concurrency,
                attempts=3,
                batch_done=news_batch_done,
            )

            async def news_lane() -> None:
                try:
                    await news
                finally:
                    await finish_news_signal()

            analysts_lane: Awaitable[None]
            if deps.analyst_provider is not None:
                analysts_lane = _fetch_lane(
                    shared,
                    "analysts",
                    tickers,
                    fetch=deps.analyst_provider.get_analyst_data,
                    apply=_analysts_apply(deps.analyst_provider),
                    concurrency=deps.news_concurrency,
                    attempts=3,
                )
            else:
                ctx.skip_stage("analysts")
                analysts_lane = _noop()
            lanes += [
                _guarded(shared, "analysts", analysts_lane, []),
                _guarded(shared, "news", news_lane(), []),
                _guarded(shared, "sentiment", _sentiment_lane(shared, news_signals), []),
            ]
        await _run_lanes(lanes)

        ctx.set_message("Finalising…")
        late = shared.derive_failed | shared.late
        if late:
            for batch in _batches(sorted(late), deps.batch_size):
                await ctx.checkpoint()
                await _derive_batch(shared, batch)
        await _ml_stage(shared)
        await ctx.checkpoint()
        ctx.begin_stage("scoring")
        ctx.set_message("Computing the final ranking…")
        await _score(shared)
        ctx.finish_stage("scoring")
        ctx.set_message("Done.")

    return run
