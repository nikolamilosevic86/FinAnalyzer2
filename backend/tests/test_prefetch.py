"""Prefetch helper tests: bounded concurrency, transient retry, per-ticker outcomes.

``prefetch`` fetches many tickers concurrently ahead of the (sequential, DB-bound)
sync loops, so slow network I/O overlaps while writes stay simple and ordered.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from app.ingestion.base import NoDataError, ProviderError, RateLimitError
from app.sync.prefetch import CachedSource, prefetch


async def _no_sleep(_delay: float) -> None:
    return None


async def test_prefetch_returns_result_or_exception_per_ticker() -> None:
    async def fetch(ticker: str) -> str:
        if ticker == "BAD":
            raise NoDataError("nothing")
        return ticker.lower()

    results = await prefetch(fetch, ["AAA", "BAD"], concurrency=2, sleep=_no_sleep)

    assert results["AAA"] == "aaa"
    assert isinstance(results["BAD"], NoDataError)


async def test_prefetch_never_exceeds_the_concurrency_limit() -> None:
    running = 0
    peak = 0

    async def fetch(ticker: str) -> str:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        return ticker

    await prefetch(fetch, [f"T{i}" for i in range(20)], concurrency=3, sleep=_no_sleep)

    assert peak == 3


@pytest.mark.parametrize("error", [RateLimitError("429"), ProviderError("timeout")])
async def test_prefetch_retries_transient_errors_then_succeeds(error: ProviderError) -> None:
    calls = {"n": 0}

    async def fetch(ticker: str) -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise error
        return "ok"

    results = await prefetch(fetch, ["AAA"], concurrency=1, attempts=3, sleep=_no_sleep)

    assert results["AAA"] == "ok"
    assert calls["n"] == 3


async def test_prefetch_gives_up_after_the_attempt_budget() -> None:
    calls = {"n": 0}

    async def fetch(ticker: str) -> str:
        calls["n"] += 1
        raise ProviderError("down")

    results = await prefetch(fetch, ["AAA"], concurrency=1, attempts=3, sleep=_no_sleep)

    assert isinstance(results["AAA"], ProviderError)
    assert calls["n"] == 3


async def test_prefetch_does_not_retry_no_data() -> None:
    calls = {"n": 0}

    async def fetch(ticker: str) -> str:
        calls["n"] += 1
        raise NoDataError("unknown ticker")

    await prefetch(fetch, ["AAA"], concurrency=1, attempts=3, sleep=_no_sleep)

    assert calls["n"] == 1


async def test_prefetch_backs_off_exponentially_between_attempts() -> None:
    delays: list[float] = []

    async def record(delay: float) -> None:
        delays.append(delay)

    async def fetch(ticker: str) -> str:
        raise RateLimitError("429")

    await prefetch(fetch, ["AAA"], concurrency=1, attempts=3, base_delay=1.0, sleep=record)

    assert delays == [1.0, 2.0]


async def test_cached_source_serves_hits_and_reraises_stored_errors() -> None:
    cached = CachedSource(
        "edgar", {"AAA": [{"period": "FY2025"}], "BAD": ProviderError("edgar: HTTP 503")}
    )

    assert await cached.get_statements("AAA") == [{"period": "FY2025"}]
    with pytest.raises(ProviderError, match="HTTP 503"):
        await cached.get_statements("BAD")
    with pytest.raises(NoDataError):
        await cached.get_statements("MISSING")


async def test_cached_source_exposes_each_provider_method() -> None:
    cached = CachedSource("src", {"AAA": ["x"]})
    results: list[Any] = [
        await cached.get_prices("AAA"),
        await cached.get_dividends("AAA"),
        await cached.get_news("AAA"),
    ]

    assert results == [["x"], ["x"], ["x"]]
    assert cached.name == "src"
    assert cached.rank == 0
    assert CachedSource("fallback", {}, rank=1).rank == 1
