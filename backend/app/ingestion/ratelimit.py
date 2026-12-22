"""Async token-bucket rate limiter.

One limiter per provider, sized to the provider's documented limit
(design §5.1.1): yfinance ~1.5/s, Finnhub 60/min, EDGAR 10/s, FRED per docs.
"""

from __future__ import annotations

import asyncio
import time


class RateLimiter:
    """Spaces ``acquire()`` calls at least ``1 / rate_per_second`` apart.

    The first call passes through immediately; subsequent calls wait for the
    configured interval since the last call.
    """

    def __init__(self, rate_per_second: float) -> None:
        """Create a limiter.

        Args:
            rate_per_second: Maximum sustained calls per second. Must be > 0.
        """
        if rate_per_second <= 0:
            message = "rate_per_second must be positive"
            raise ValueError(message)
        self._interval = 1.0 / rate_per_second
        self._lock = asyncio.Lock()
        self._last_call: float | None = None

    async def acquire(self) -> None:
        """Wait until the next call is allowed, then record it."""
        async with self._lock:
            now = time.monotonic()
            if self._last_call is not None:
                elapsed = now - self._last_call
                remaining = self._interval - elapsed
                if remaining > 0:
                    await asyncio.sleep(remaining)
                    now = time.monotonic()
            self._last_call = now
