"""Tests for the provider abstraction: chain fallback, rate limiter, circuit
breaker (P0.5). All tests use fake providers — no live calls.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import pytest
from app.ingestion.base import (
    DataProvider,
    NoDataError,
    ProviderError,
    RateLimitError,
)
from app.ingestion.chain import ProviderChain
from app.ingestion.ratelimit import RateLimiter


class StubProvider(DataProvider):
    """Provider stub returning canned results or raising."""

    name = "stub"

    def __init__(self, fail: bool = False, result: Any = None) -> None:
        self.fail = fail
        self.result = result
        self.calls = 0

    async def get_prices(self, ticker: str) -> Any:
        self.calls += 1
        if self.fail:
            raise ProviderError(f"{self.name} failed for {ticker}")
        return self.result


class AlwaysFailingProvider(StubProvider):
    name = "failing"

    def __init__(self) -> None:
        super().__init__(fail=True)


class WorkingProvider(StubProvider):
    name = "working"

    def __init__(self) -> None:
        super().__init__(result={"close": 123.45})


class NoDataProvider(StubProvider):
    """A provider that does not cover a domain (e.g. Finnhub EU news)."""

    name = "nodata"

    def __init__(self) -> None:
        super().__init__(fail=False)

    async def get_prices(self, ticker: str) -> Any:
        raise NoDataError(f"{self.name} does not cover {ticker}")


def test_provider_error_is_typed_not_bare() -> None:
    """Provider failures raise typed exceptions, never bare Exception."""
    for exc in (ProviderError, NoDataError, RateLimitError):
        assert issubclass(exc, Exception)
    assert issubclass(NoDataError, ProviderError)
    assert issubclass(RateLimitError, ProviderError)


async def test_provider_chain_returns_first_success() -> None:
    """Chain returns the first provider's result when it succeeds."""
    chain = ProviderChain([WorkingProvider(), AlwaysFailingProvider()])
    result = await chain.get_prices("NVDA")
    assert result == {"close": 123.45}


async def test_provider_chain_falls_back_on_failure() -> None:
    """When the primary fails, the chain tries the next provider."""
    primary = AlwaysFailingProvider()
    fallback = WorkingProvider()
    chain = ProviderChain([primary, fallback])
    result = await chain.get_prices("NVDA")
    assert result == {"close": 123.45}
    assert primary.calls == 1
    assert fallback.calls == 1


async def test_provider_chain_skips_no_data_and_falls_back() -> None:
    """NoDataError (domain not covered) triggers fallback like a failure."""
    chain = ProviderChain([NoDataProvider(), WorkingProvider()])
    result = await chain.get_prices("NVDA")
    assert result == {"close": 123.45}


async def test_provider_chain_raises_when_all_fail() -> None:
    """When every provider fails, the chain raises the last error."""
    chain = ProviderChain([AlwaysFailingProvider(), AlwaysFailingProvider()])
    with pytest.raises(ProviderError):
        await chain.get_prices("NVDA")


async def test_circuit_breaker_opens_after_n_failures() -> None:
    """After 5 consecutive failures the provider is skipped without a call."""
    primary = AlwaysFailingProvider()
    fallback = WorkingProvider()
    chain = ProviderChain([primary, fallback], failure_threshold=5)

    # Each call: primary fails (counted), fallback succeeds.
    for _ in range(5):
        result = await chain.get_prices("NVDA")
        assert result == {"close": 123.45}
    assert primary.calls == 5

    # Circuit open: primary is not called again; fallback serves directly.
    result = await chain.get_prices("NVDA")
    assert result == {"close": 123.45}
    assert primary.calls == 5  # unchanged — breaker open
    assert chain.health_status("failing") == "open"


async def test_circuit_breaker_raises_when_all_open() -> None:
    """When every provider's breaker is open, the chain raises."""
    chain = ProviderChain([AlwaysFailingProvider(), AlwaysFailingProvider()], failure_threshold=2)
    # Two providers × threshold failures → both breakers open.
    for _ in range(2):
        with pytest.raises(ProviderError):
            await chain.get_prices("NVDA")
    with pytest.raises(ProviderError):
        await chain.get_prices("NVDA")


async def test_circuit_breaker_half_open_after_cooldown() -> None:
    """After the cooldown the breaker half-opens and probes the provider."""
    primary = AlwaysFailingProvider()
    fallback = WorkingProvider()
    chain = ProviderChain([primary, fallback], failure_threshold=2, cooldown_seconds=0.05)

    # Two calls: primary fails twice → breaker opens.
    for _ in range(2):
        await chain.get_prices("NVDA")
    assert primary.calls == 2

    # While open: primary is skipped.
    await chain.get_prices("NVDA")
    assert primary.calls == 2

    # Cooldown elapsed → half-open probe goes through to the primary again.
    await asyncio.sleep(0.06)
    await chain.get_prices("NVDA")
    assert primary.calls == 3  # probe reached the primary


async def test_health_recorded_per_provider() -> None:
    """Chain records per-provider health state."""
    primary = AlwaysFailingProvider()
    fallback = WorkingProvider()
    chain = ProviderChain([primary, fallback])
    await chain.get_prices("NVDA")

    assert chain.health_status("failing") == "degraded"
    assert chain.health_status("working") == "healthy"
    assert chain.last_failure_at("failing") is not None
    assert isinstance(chain.last_failure_at("failing"), datetime)


async def test_rate_limiter_respects_documented_limit() -> None:
    """Rate limiter spaces calls to at least the configured interval."""
    limiter = RateLimiter(rate_per_second=50)  # 20 ms between calls
    timestamps: list[float] = []
    loop = asyncio.get_running_loop()

    for _ in range(3):
        await limiter.acquire()
        timestamps.append(loop.time())

    gap1 = timestamps[1] - timestamps[0]
    gap2 = timestamps[2] - timestamps[1]
    assert gap1 >= 0.018, f"gap {gap1:.4f}s below 20ms interval"
    assert gap2 >= 0.018, f"gap {gap2:.4f}s below 20ms interval"


async def test_rate_limiter_allows_immediate_first_call() -> None:
    """The first acquire does not wait."""
    limiter = RateLimiter(rate_per_second=1)  # 1 s interval
    loop = asyncio.get_running_loop()
    start = loop.time()
    await limiter.acquire()
    assert loop.time() - start < 0.1


async def test_no_data_does_not_open_the_circuit_breaker() -> None:
    """A provider that merely lacks coverage for tickers stays closed (not unhealthy)."""
    primary = NoDataProvider()
    fallback = WorkingProvider()
    chain = ProviderChain([primary, fallback], failure_threshold=3)

    for _ in range(10):
        assert await chain.get_prices("SAP.DE") == {"close": 123.45}

    assert chain.health_status("nodata") != "open"


async def test_an_outage_is_not_reported_as_no_data_when_a_later_provider_has_none() -> None:
    """Primary down + fallback 'no data' must stay a retryable outage, not a final answer."""
    from app.ingestion.base import NoDataError

    chain = ProviderChain([AlwaysFailingProvider(), NoDataProvider()])

    with pytest.raises(ProviderError) as raised:
        await chain.get_prices("AAPL")

    assert not isinstance(raised.value, NoDataError)
