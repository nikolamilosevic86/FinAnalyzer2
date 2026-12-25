"""Concurrent prefetch for the sync loops (pipeline speed + stability).

The sync services (:func:`~app.sync.prices.sync_prices`,
:func:`~app.sync.fundamentals.sync_statements`, ...) fetch one ticker at a
time, so network latency dominates. :func:`prefetch` fetches a whole batch
concurrently (bounded; each provider still enforces its own rate limit), retrying
transient failures with exponential backoff. The results are then served to the
unchanged sync loops through :class:`CachedSource`, which keeps DB writes simple
and ordered while the slow I/O overlaps.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.logging import get_logger
from app.ingestion.base import NoDataError, ProviderError

logger = get_logger(__name__)

DEFAULT_CONCURRENCY = 8
DEFAULT_ATTEMPTS = 3
DEFAULT_BASE_DELAY_SECONDS = 1.0

Sleep = Callable[[float], Awaitable[None]]


async def fetch_with_retry(
    fetch: Callable[[str], Awaitable[Any]],
    ticker: str,
    *,
    attempts: int,
    base_delay: float,
    sleep: Sleep,
) -> Any:
    """Fetch one ticker, retrying transient errors; returns the result or the last error.

    ``NoDataError`` is a definitive answer and is returned without retrying.
    """
    error: Exception | None = None
    for attempt in range(attempts):
        try:
            return await fetch(ticker)
        except NoDataError as exc:
            return exc  # a definitive answer — never retried
        except ProviderError as exc:
            error = exc
            if attempt < attempts - 1:
                await sleep(base_delay * 2**attempt)
        except Exception as exc:  # noqa: BLE001 - one malformed payload must not kill a batch
            logger.warning("prefetch_unexpected_error", ticker=ticker, error=str(exc))
            return ProviderError(f"unexpected error for {ticker}: {type(exc).__name__}")
    assert error is not None  # noqa: S101 - loop ran at least once
    logger.warning("prefetch_gave_up", ticker=ticker, error=str(error))
    return error


async def prefetch(
    fetch: Callable[[str], Awaitable[Any]],
    tickers: list[str],
    *,
    concurrency: int = DEFAULT_CONCURRENCY,
    attempts: int = DEFAULT_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY_SECONDS,
    sleep: Sleep = asyncio.sleep,
) -> dict[str, Any]:
    """Fetch ``tickers`` concurrently; map each to its result or its final exception.

    Args:
        fetch: Async callable fetching one ticker (usually a provider method).
        tickers: Tickers to fetch.
        concurrency: Maximum simultaneous fetches.
        attempts: Tries per ticker for transient errors (``NoDataError`` is final).
        base_delay: Backoff base in seconds; doubles after every failed attempt.
        sleep: Injectable sleeper (tests).

    Returns:
        ``{ticker: result | ProviderError}`` — never raises for provider errors.
    """
    gate = asyncio.Semaphore(concurrency)

    async def one(ticker: str) -> tuple[str, Any]:
        async with gate:
            outcome = await fetch_with_retry(
                fetch, ticker, attempts=attempts, base_delay=base_delay, sleep=sleep
            )
        return ticker, outcome

    return dict(await asyncio.gather(*(one(ticker) for ticker in tickers)))


def is_transient(outcome: Any) -> bool:
    """Whether a prefetch outcome is a retryable outage (not a definitive "no data")."""
    return isinstance(outcome, ProviderError) and not isinstance(outcome, NoDataError)


class CachedSource:
    """Serves prefetched results through the provider-method interface.

    A stored exception is re-raised on access, so the sync loops record the
    same per-ticker failure they would have seen with a live call.
    """

    def __init__(self, name: str, results: dict[str, Any], rank: int = 0) -> None:
        """Wrap ``results`` (ticker → payload | exception) as a provider named ``name``.

        Args:
            name: Provider name recorded as the data ``source``.
            results: Prefetched outcomes (see :func:`prefetch`).
            rank: Precedence for statement sources (lower wins).
        """
        self.name = name
        self.rank = rank
        self._results = results

    def _get(self, ticker: str) -> Any:
        if ticker not in self._results:
            raise NoDataError(f"{self.name}: no prefetched data for {ticker}")
        outcome = self._results[ticker]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def get_prices(self, ticker: str) -> Any:
        """Prefetched daily bars."""
        return self._get(ticker)

    async def get_statements(self, ticker: str) -> Any:
        """Prefetched statement rows."""
        return self._get(ticker)

    async def get_dividends(self, ticker: str) -> Any:
        """Prefetched dividend events."""
        return self._get(ticker)

    async def get_news(self, ticker: str) -> Any:
        """Prefetched news items."""
        return self._get(ticker)

    async def get_quote(self, ticker: str) -> Any:
        """Prefetched quote fields."""
        return self._get(ticker)

    async def get_analyst_data(self, ticker: str) -> Any:
        """Prefetched analyst consensus."""
        return self._get(ticker)
