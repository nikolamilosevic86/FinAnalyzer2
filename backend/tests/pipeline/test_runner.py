"""Pipeline runner tests: stage order, batching, failure isolation, publishing.

The runner is driven through a real :class:`PipelineController` against an
in-memory database, with fake providers/jobs at the external boundaries.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import pytest
from app.db.models import Company
from app.ingestion.base import NoDataError, ProviderError
from app.pipeline.controller import PipelineController, PipelineState, PipelineStatus
from app.pipeline.runner import PipelineDeps, make_runner
from sqlalchemy.ext.asyncio import AsyncSession


class FakePrices:
    """Price provider: ``BAD`` has no data; every call is recorded."""

    name = "fake-prices"

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.periods: dict[str, str] = {}

    async def get_prices(self, ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        self.calls.append(ticker)
        self.periods[ticker] = period
        if ticker == "BAD":
            raise NoDataError("no data")
        return [
            {
                "ticker": ticker,
                "date": "2026-12-18",
                "open": Decimal("1"),
                "high": Decimal("1"),
                "low": Decimal("1"),
                "close": Decimal("1"),
                "adj_close": Decimal("1"),
                "volume": 10,
            }
        ]


class FakeNews:
    """News provider returning no items (the sync still counts the tickers)."""

    name = "fake-news"

    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    async def get_news(self, ticker: str, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.batches.append([ticker])
        return []


class Recorder:
    """Records job invocations and returns canned results."""

    def __init__(self, sentiment: list[dict[str, Any]] | None = None) -> None:
        self.seed_calls = 0
        self.scoring_calls = 0
        self.sentiment_calls = 0
        self._sentiment = sentiment or [{"scored": 0, "failed": 0, "error": None}]

    async def seed(self, session: AsyncSession) -> int:
        self.seed_calls += 1
        for ticker in ("AAA", "BBB", "BAD", "DDD", "EEE"):
            session.add(Company(ticker=ticker, name=ticker, currency="USD", is_sp500=True))
        await session.commit()
        return 5

    async def scoring(self, session: AsyncSession) -> dict[str, Any]:
        self.scoring_calls += 1
        return {"published": True, "scored": 3}

    async def sentiment(self, session: AsyncSession) -> dict[str, Any]:
        index = min(self.sentiment_calls, len(self._sentiment) - 1)
        self.sentiment_calls += 1
        return self._sentiment[index]


class FakeStatements:
    """Statement provider with canned outcomes; records every ticker it was asked for."""

    def __init__(self, name: str, outcomes: dict[str, Any] | None = None) -> None:
        self.name = name
        self.calls: list[str] = []
        self._outcomes = outcomes or {}

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        self.calls.append(ticker)
        outcome = self._outcomes.get(ticker)
        if isinstance(outcome, list) and outcome and isinstance(outcome[0], Exception):
            error = outcome.pop(0)  # fail once, then fall through (transient)
            raise error
        if outcome is None:
            raise NoDataError("none")
        return outcome


def _stmt_rows(ticker: str) -> list[dict[str, Any]]:
    return [
        {
            "ticker": ticker,
            "period": "FY2025",
            "period_end": "2025-12-31",
            "stmt_type": "income",
            "values": {"Revenues": 100.0},
        }
    ]


class FakeDividends:
    async def get_dividends(self, ticker: str) -> list[dict[str, Any]]:
        return []


def _deps(recorder: Recorder, prices: FakePrices, news: FakeNews, **over: Any) -> PipelineDeps:
    base: dict[str, Any] = {
        "seed_universe": recorder.seed,
        "price_provider": prices,
        "us_statement_provider": FakeStatements("edgar"),
        "eu_statement_provider": FakeStatements("yahoo_statements"),
        "dividends_provider": FakeDividends(),
        "news_provider": news,
        "sentiment_job": recorder.sentiment,
        "scoring_job": recorder.scoring,
        "batch_size": 2,
        "base_delay": 0.0,
    }
    base.update(over)
    return PipelineDeps(**base)


def _factory(session: AsyncSession) -> Any:
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


async def _run_to_end(controller: PipelineController) -> PipelineStatus:
    controller.start()
    for _ in range(500):
        if controller.status().state not in (PipelineState.RUNNING, PipelineState.PAUSING):
            break
        await asyncio.sleep(0.01)
    return controller.status()


def _stage(status: PipelineStatus, name: str) -> Any:
    return next(stage for stage in status.stages if stage.name == name)


async def test_empty_universe_is_seeded_then_all_stages_run(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert recorder.seed_calls == 1
    assert sorted(prices.calls) == ["AAA", "BAD", "BBB", "DDD", "EEE"]
    assert [stage.name for stage in status.stages] == [
        "universe",
        "prices",
        "statements",
        "derived",
        "analysts",
        "news",
        "sentiment",
        "history",
        "ml",
        "scoring",
    ]


async def test_existing_universe_skips_seeding(db_session: AsyncSession) -> None:
    db_session.add(Company(ticker="AAA", name="AAA", currency="USD", is_sp500=True))
    await db_session.commit()
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)

    assert recorder.seed_calls == 0
    assert _stage(status, "universe").status == "skipped"
    assert prices.calls == ["AAA"]


async def test_per_ticker_failures_are_counted_not_fatal(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)
    stage = _stage(status, "prices")

    assert stage.status == "done"
    assert (stage.done, stage.total, stage.failed) == (5, 5, 1)


async def test_scoring_is_published_interim_and_at_the_end(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)

    assert recorder.scoring_calls >= 2
    assert status.published_runs == recorder.scoring_calls


async def test_missing_nlp_runtime_skips_sentiment_but_completes(db_session: AsyncSession) -> None:
    recorder = Recorder(sentiment=[{"scored": 0, "failed": 0, "error": "NLP runtime unavailable"}])
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, FakePrices(), FakeNews()))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert _stage(status, "sentiment").status == "skipped"
    assert "NLP runtime unavailable" in status.message or recorder.scoring_calls >= 2


async def test_sentiment_loops_until_queue_is_drained(db_session: AsyncSession) -> None:
    recorder = Recorder(
        sentiment=[
            {"scored": 500, "failed": 0, "error": None},
            {"scored": 120, "failed": 0, "error": None},
            {"scored": 0, "failed": 0, "error": None},
        ]
    )
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, FakePrices(), FakeNews()))
    )

    status = await _run_to_end(controller)

    assert recorder.sentiment_calls >= 3  # one drain per news batch, each until empty
    assert _stage(status, "sentiment").done == 620


async def test_stop_between_batches_halts_remaining_stages(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, batch_size=1))
    )
    original = prices.get_prices

    async def stopping(ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        controller.stop()
        return await original(ticker, period)

    prices.get_prices = stopping  # type: ignore[method-assign]

    controller.start()
    for _ in range(300):
        if controller.status().state is PipelineState.STOPPED:
            break
        await asyncio.sleep(0.01)
    status = controller.status()

    assert status.state is PipelineState.STOPPED
    assert len(prices.calls) == 1
    assert recorder.scoring_calls == 0


@pytest.mark.parametrize("batch_size", [1, 2, 10])
async def test_prices_are_fetched_in_batches(db_session: AsyncSession, batch_size: int) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, batch_size=batch_size))
    )

    status = await _run_to_end(controller)

    assert _stage(status, "prices").done == 5


async def test_prices_and_news_download_concurrently(db_session: AsyncSession) -> None:
    """Independent stages overlap: each waits for the other, so a sequential run would hang."""
    prices_started = asyncio.Event()
    news_started = asyncio.Event()
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    original_prices, original_news = prices.get_prices, news.get_news

    async def gated_prices(ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        prices_started.set()
        await asyncio.wait_for(news_started.wait(), timeout=5)
        return await original_prices(ticker, period)

    async def gated_news(ticker: str, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        news_started.set()
        await asyncio.wait_for(prices_started.wait(), timeout=5)
        return await original_news(ticker, *args, **kwargs)

    prices.get_prices = gated_prices  # type: ignore[method-assign]
    news.get_news = gated_news  # type: ignore[method-assign]
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED


async def test_transient_price_failure_is_retried_not_counted_failed(
    db_session: AsyncSession,
) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    original = prices.get_prices
    attempts: dict[str, int] = {}

    async def flaky(ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        attempts[ticker] = attempts.get(ticker, 0) + 1
        if ticker == "AAA" and attempts[ticker] == 1:
            raise ProviderError("timeout")
        return await original(ticker, period)

    prices.get_prices = flaky  # type: ignore[method-assign]
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)

    assert attempts["AAA"] == 2
    assert _stage(status, "prices").failed == 1  # only BAD (no data) is a real failure


async def test_us_statements_fall_back_to_yahoo_when_edgar_has_none(
    db_session: AsyncSession,
) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    edgar = FakeStatements("edgar", {"AAA": _stmt_rows("AAA")})
    yahoo = FakeStatements("yahoo_statements", {"BBB": _stmt_rows("BBB")})
    deps = _deps(recorder, prices, news, us_statement_provider=edgar, eu_statement_provider=yahoo)
    controller = PipelineController(make_runner(_factory(db_session), deps))

    status = await _run_to_end(controller)
    stage = _stage(status, "statements")

    assert sorted(edgar.calls) == ["AAA", "BAD", "BBB", "DDD", "EEE"]
    assert sorted(yahoo.calls) == ["BAD", "BBB", "DDD", "EEE"]  # only EDGAR's misses
    assert (stage.done, stage.failed) == (5, 3)  # BAD, DDD, EEE have no statements anywhere


async def test_eu_tickers_use_the_yahoo_statements_provider_only(
    db_session: AsyncSession,
) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    edgar = FakeStatements("edgar", {"AAA": _stmt_rows("AAA")})
    yahoo = FakeStatements("yahoo_statements", {"DDD": _stmt_rows("DDD")})
    deps = _deps(
        recorder,
        prices,
        news,
        us_statement_provider=edgar,
        eu_statement_provider=yahoo,
        eu_tickers={"DDD"},
    )
    controller = PipelineController(make_runner(_factory(db_session), deps))

    await _run_to_end(controller)

    assert "DDD" not in edgar.calls
    assert "DDD" in yahoo.calls


async def test_a_crashing_stage_is_marked_failed_and_the_run_continues(
    db_session: AsyncSession,
) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    async def broken(session: AsyncSession) -> dict[str, Any]:
        raise RuntimeError("model exploded")

    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, sentiment_job=broken))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert _stage(status, "sentiment").status == "failed"
    assert _stage(status, "scoring").status == "done"


async def _seed_history(session: AsyncSession, ticker: str, first_day: Any) -> None:
    from app.db.models import PriceDaily

    value = Decimal("1")
    session.add(
        PriceDaily(
            ticker=ticker,
            date=first_day,
            open=value,
            high=value,
            low=value,
            close=value,
            adj_close=value,
            volume=1,
        )
    )
    await session.commit()


async def test_companies_without_deep_history_are_backfilled_with_ten_years(
    db_session: AsyncSession,
) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    await _run_to_end(controller)

    assert set(prices.periods.values()) == {"10y"}
    assert sorted(prices.periods) == ["AAA", "BAD", "BBB", "DDD", "EEE"]


async def test_companies_with_deep_history_only_get_the_daily_update(
    db_session: AsyncSession,
) -> None:
    from datetime import date, timedelta

    for ticker in ("AAA", "BBB"):
        db_session.add(Company(ticker=ticker, name=ticker, currency="USD", is_sp500=True))
    await db_session.commit()
    await _seed_history(db_session, "AAA", date.today() - timedelta(days=3000))
    await _seed_history(db_session, "BBB", date.today() - timedelta(days=100))
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    await _run_to_end(controller)

    assert prices.periods == {"AAA": "1y", "BBB": "10y"}


async def test_a_failing_batch_write_fails_only_that_batch_not_the_lane(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.pipeline import runner as runner_module

    original = runner_module.sync_prices
    calls = {"n": 0}

    async def flaky_sync(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("integer out of range")
        return await original(*args, **kwargs)

    monkeypatch.setattr(runner_module, "sync_prices", flaky_sync)
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)
    stage = _stage(status, "prices")

    assert status.state is PipelineState.COMPLETED
    assert stage.status == "done"
    assert stage.done == 5
    # The failed batch is retried at the end of the lane; only BAD (no data) stays failed.
    assert stage.failed == 1


class FakeQuotes:
    """Quote/analyst provider; ``BAD`` has no data. Records calls."""

    name = "fake-quotes"

    def __init__(self) -> None:
        self.quote_calls: list[str] = []
        self.analyst_calls: list[str] = []

    async def get_quote(self, ticker: str) -> dict[str, Any]:
        self.quote_calls.append(ticker)
        if ticker == "BAD":
            raise NoDataError("none")
        return {"ticker": ticker, "market_cap": 5_000.0, "trailing_pe": 12.0}

    async def get_analyst_data(self, ticker: str) -> dict[str, Any]:
        self.analyst_calls.append(ticker)
        if ticker == "BAD":
            raise NoDataError("none")
        return {
            "ticker": ticker,
            "distribution": {"strong_buy": 1, "buy": 2, "hold": 1, "sell": 0, "strong_sell": 0},
            "mean_target": 10.0,
            "analyst_count": 4,
        }


async def test_analyst_consensus_is_fetched_and_stored_for_every_company(
    db_session: AsyncSession,
) -> None:
    from app.db.models import AnalystData
    from sqlalchemy import select

    recorder, prices, news, quotes = Recorder(), FakePrices(), FakeNews(), FakeQuotes()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, analyst_provider=quotes))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert _stage(status, "analysts").status == "done"
    # "no analyst coverage" is an answer, not a failure.
    assert _stage(status, "analysts").failed == 0
    stored = set((await db_session.execute(select(AnalystData.ticker))).scalars())
    assert stored == {"AAA", "BBB", "DDD", "EEE"}


async def test_quotes_enrich_derived_valuation_multiples(db_session: AsyncSession) -> None:
    from app.db.models import FundamentalsSnapshot
    from sqlalchemy import select

    recorder, prices, news, quotes = Recorder(), FakePrices(), FakeNews(), FakeQuotes()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, quotes_provider=quotes))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    snapshot = (
        await db_session.execute(
            select(FundamentalsSnapshot).where(FundamentalsSnapshot.ticker == "AAA")
        )
    ).scalar_one()
    assert snapshot.json_payload["market_cap"] == 5_000.0
    assert snapshot.json_payload["pe_ratio"] == 12.0


async def test_ml_model_runs_before_the_final_scoring(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    order: list[str] = []

    async def ml(session: AsyncSession) -> dict[str, Any]:
        order.append(f"ml@{recorder.scoring_calls}")
        return {"status": "ok", "tickers_scored": 4}

    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, ml_job=ml))
    )

    status = await _run_to_end(controller)

    assert _stage(status, "ml").status == "done"
    assert order and recorder.scoring_calls >= 2
    # ML ran after the interim runs and before the last scoring call.
    assert order == [f"ml@{recorder.scoring_calls - 1}"]


async def test_ml_skipped_with_a_reason_does_not_fail_the_run(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    async def ml(session: AsyncSession) -> dict[str, Any]:
        return {"status": "skipped", "reason": "not enough history"}

    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, ml_job=ml))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert _stage(status, "ml").status == "skipped"
    assert _stage(status, "scoring").status == "done"


async def test_a_crashing_ml_job_is_isolated(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    async def ml(session: AsyncSession) -> dict[str, Any]:
        raise RuntimeError("boom")

    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, ml_job=ml))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert _stage(status, "ml").status == "failed"
    assert _stage(status, "scoring").status == "done"


class CrashingPrices(FakePrices):
    async def get_prices(self, ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        raise RuntimeError("provider bug")


async def test_failing_every_price_fetch_does_not_block_derived_or_scoring(
    db_session: AsyncSession,
) -> None:
    """A provider that blows up on every call must not leave dependants waiting."""
    recorder, news = Recorder(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, CrashingPrices(), news))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert _stage(status, "derived").status == "done"
    assert _stage(status, "scoring").status == "done"


async def test_stop_while_waiting_on_a_slow_lane_ends_the_run(db_session: AsyncSession) -> None:
    recorder, news = Recorder(), FakeNews()

    class SlowPrices(FakePrices):
        async def get_prices(self, ticker: str, period: str = "1y") -> list[dict[str, Any]]:
            await asyncio.sleep(30)
            return []

    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, SlowPrices(), news))
    )
    controller.start()
    await asyncio.sleep(0.2)

    controller.stop()
    for _ in range(200):
        if controller.status().state is PipelineState.STOPPED:
            break
        await asyncio.sleep(0.01)

    assert controller.status().state is PipelineState.STOPPED


async def test_pause_holds_every_lane_and_resume_completes(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )
    controller.start()
    controller.pause()
    await asyncio.sleep(0.3)
    calls_while_paused = len(prices.calls)
    await asyncio.sleep(0.3)

    assert controller.status().state in (PipelineState.PAUSED, PipelineState.PAUSING)
    assert len(prices.calls) == calls_while_paused

    controller.resume()
    for _ in range(500):
        if controller.status().state is PipelineState.COMPLETED:
            break
        await asyncio.sleep(0.01)

    assert controller.status().state is PipelineState.COMPLETED


async def test_ml_scope_runs_only_the_data_the_model_needs(db_session: AsyncSession) -> None:
    recorder, prices, news, quotes = Recorder(), FakePrices(), FakeNews(), FakeQuotes()
    ml_calls: list[int] = []

    async def ml(session: AsyncSession) -> dict[str, Any]:
        ml_calls.append(1)
        return {"status": "ok", "tickers_scored": 4}

    controller = PipelineController(
        make_runner(
            _factory(db_session),
            _deps(recorder, prices, news, analyst_provider=quotes, ml_job=ml),
            scope="ml",
        )
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert [stage.name for stage in status.stages] == [
        "universe",
        "prices",
        "statements",
        "derived",
        "history",
        "ml",
        "scoring",
    ]
    assert news.batches == []
    assert quotes.analyst_calls == []
    assert recorder.sentiment_calls == 0
    assert ml_calls == [1]
    assert _stage(status, "ml").status == "done"
    assert recorder.scoring_calls == 1  # no interim runs: only the final ranking


async def test_ml_below_gate_is_a_finished_stage_with_a_message(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    async def ml(session: AsyncSession) -> dict[str, Any]:
        return {"status": "below_gate", "reason": "model did not pass the AUC gate (auc=0.540)"}

    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, ml_job=ml), scope="ml")
    )

    status = await _run_to_end(controller)

    assert _stage(status, "ml").status == "done"
    assert status.state is PipelineState.COMPLETED


async def _mixed_universe(session: AsyncSession) -> None:
    session.add_all(
        [
            Company(ticker="IDX", name="Index member", currency="USD", is_sp500=True),
            Company(ticker="NDX", name="Nasdaq member", currency="USD", is_nasdaq100=True),
            Company(ticker="MICRO", name="Outside every index", currency="USD"),
        ]
    )
    await session.commit()


async def test_core_scope_downloads_only_index_members(db_session: AsyncSession) -> None:
    await _mixed_universe(db_session)
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert sorted(prices.calls) == ["IDX", "NDX"]


async def test_full_scope_downloads_every_active_company(db_session: AsyncSession) -> None:
    from app.universe import save_scope

    await _mixed_universe(db_session)
    await save_scope(db_session, "full")
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news))
    )

    await _run_to_end(controller)

    assert sorted(prices.calls) == ["IDX", "MICRO", "NDX"]


async def test_a_failing_interim_scoring_run_does_not_stop_the_derived_lane(
    db_session: AsyncSession,
) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()
    calls = {"n": 0}

    async def flaky_scoring(session: AsyncSession) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("scoring bug")
        return {"published": True, "scored": 3}

    controller = PipelineController(
        make_runner(_factory(db_session), _deps(recorder, prices, news, scoring_job=flaky_scoring))
    )

    status = await _run_to_end(controller)

    assert status.state is PipelineState.COMPLETED
    assert _stage(status, "derived").status == "done"
    assert _stage(status, "derived").done == 5
    assert _stage(status, "scoring").status == "done"


class FakeHistory:
    """Monthly-history + first-reported-facts provider; records every call."""

    def __init__(self) -> None:
        self.chart_calls: list[str] = []
        self.fact_calls: list[str] = []

    async def get_monthly_history(self, ticker: str) -> dict[str, Any]:
        from datetime import date

        self.chart_calls.append(ticker)
        if ticker == "BAD":
            raise NoDataError("no chart")
        return {
            "bars": [
                {
                    "month": date(2020, 1, 1),
                    "close": 10.0,
                    "adj_close": 10.0,
                    "high": 11.0,
                    "dividend": 0.0,
                }
            ],
            "splits": [],
        }

    async def get_first_reported_facts(self, ticker: str) -> list[dict[str, Any]]:
        from datetime import date

        self.fact_calls.append(ticker)
        return [
            {
                "concept": "revenue",
                "period_end": date(2019, 12, 31),
                "value": 1.0,
                "filed_on": date(2020, 2, 1),
            }
        ]


async def test_ml_scope_downloads_the_clean_training_history(db_session: AsyncSession) -> None:
    from app.db.models import MlFundamental, MlPriceMonthly
    from sqlalchemy import func, select

    recorder, prices, news, history = Recorder(), FakePrices(), FakeNews(), FakeHistory()

    async def ml(session: AsyncSession) -> dict[str, Any]:
        return {"status": "ok"}

    deps = _deps(
        recorder,
        prices,
        news,
        ml_job=ml,
        history_chart=history,
        history_edgar=history,
        eu_tickers={"EEE"},
    )
    status = await _run_to_end(
        PipelineController(make_runner(_factory(db_session), deps, scope="ml"))
    )

    assert status.state is PipelineState.COMPLETED
    assert "history" in [stage.name for stage in status.stages]
    assert _stage(status, "history").status == "done"
    assert sorted(history.chart_calls) == ["AAA", "BAD", "BBB", "DDD", "EEE"]
    assert "EEE" not in history.fact_calls  # no SEC filings for European names
    bars = await db_session.scalar(select(func.count()).select_from(MlPriceMonthly))
    facts = await db_session.scalar(select(func.count(func.distinct(MlFundamental.ticker))))
    assert bars == 4
    assert facts == 4


async def test_full_refresh_downloads_only_missing_or_stale_history(
    db_session: AsyncSession,
) -> None:
    from datetime import UTC, date, datetime, timedelta

    from app.db.models import MlPriceMonthly

    last_month = (datetime.now(UTC).date().replace(day=1) - timedelta(days=1)).replace(day=1)
    for ticker in ("FRESH", "OLD", "NEW"):
        db_session.add(Company(ticker=ticker, name=ticker, currency="USD", is_sp500=True))
    await db_session.flush()
    for ticker, month in (("FRESH", last_month), ("OLD", date(2020, 1, 1))):
        db_session.add(
            MlPriceMonthly(ticker=ticker, month=month, close=1, adj_close=1, high=1, dividend=0)
        )
    await db_session.commit()
    recorder, prices, news, history = Recorder(), FakePrices(), FakeNews(), FakeHistory()
    deps = _deps(recorder, prices, news, history_chart=history, history_edgar=history)

    await _run_to_end(PipelineController(make_runner(_factory(db_session), deps)))

    assert sorted(history.chart_calls) == ["NEW", "OLD"]


async def test_history_stage_is_skipped_without_providers(db_session: AsyncSession) -> None:
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    status = await _run_to_end(
        PipelineController(make_runner(_factory(db_session), _deps(recorder, prices, news)))
    )

    assert _stage(status, "history").status == "skipped"


async def test_ml_run_reseeds_when_sp500_entry_dates_are_missing(db_session: AsyncSession) -> None:
    """After the upgrade no member has an entry date, so the training set would be empty."""
    db_session.add(Company(ticker="AAA", name="AAA", currency="USD", is_sp500=True))
    await db_session.commit()
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    async def ml(session: AsyncSession) -> dict[str, Any]:
        return {"status": "ok"}

    deps = _deps(recorder, prices, news, ml_job=ml)
    await _run_to_end(PipelineController(make_runner(_factory(db_session), deps, scope="ml")))

    assert recorder.seed_calls == 1


async def test_full_refresh_does_not_reseed_for_missing_entry_dates(
    db_session: AsyncSession,
) -> None:
    db_session.add(Company(ticker="AAA", name="AAA", currency="USD", is_sp500=True))
    await db_session.commit()
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    await _run_to_end(
        PipelineController(make_runner(_factory(db_session), _deps(recorder, prices, news)))
    )

    assert recorder.seed_calls == 0


async def test_a_batch_whose_write_failed_is_retried_at_the_end_of_the_lane(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.pipeline import runner as runner_module

    original = runner_module.sync_prices
    calls = {"n": 0}

    async def flaky_sync(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("deadlock detected")
        return await original(*args, **kwargs)

    monkeypatch.setattr(runner_module, "sync_prices", flaky_sync)
    recorder, prices, news = Recorder(), FakePrices(), FakeNews()

    status = await _run_to_end(
        PipelineController(make_runner(_factory(db_session), _deps(recorder, prices, news)))
    )
    stage = _stage(status, "prices")

    assert stage.status == "done"
    assert stage.failed == 1  # only BAD (no data); the failed batch was recovered
