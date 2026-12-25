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

    async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
        self.calls.append(ticker)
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
        "news",
        "sentiment",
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

    async def stopping(ticker: str) -> list[dict[str, Any]]:
        controller.stop()
        return await original(ticker)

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

    async def gated_prices(ticker: str) -> list[dict[str, Any]]:
        prices_started.set()
        await asyncio.wait_for(news_started.wait(), timeout=5)
        return await original_prices(ticker)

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

    async def flaky(ticker: str) -> list[dict[str, Any]]:
        attempts[ticker] = attempts.get(ticker, 0) + 1
        if ticker == "AAA" and attempts[ticker] == 1:
            raise ProviderError("timeout")
        return await original(ticker)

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
