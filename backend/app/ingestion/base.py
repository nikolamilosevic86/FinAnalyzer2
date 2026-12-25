"""Data provider interface and exception hierarchy (design §5.1).

Every ingestion source implements :class:`DataProvider` with one method per
data domain. Providers that do not cover a domain raise :class:`NoDataError`
(e.g. Finnhub company news for European tickers) so the
:class:`~app.ingestion.chain.ProviderChain` can fall back transparently.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

__all__ = [
    "DataProvider",
    "NoDataError",
    "ProviderError",
    "RateLimitError",
]


# History windows accepted by price providers (validated; never free text).
PRICE_PERIODS = frozenset({"1y", "5y", "10y", "max"})
DEFAULT_PRICE_PERIOD = "1y"


class ProviderError(Exception):
    """Base class for provider failures.

    Raised on transport errors, malformed responses, or upstream outages.
    Never raised for a legitimate empty result — that is :class:`NoDataError`.
    """


class NoDataError(ProviderError):
    """The provider does not cover this ticker/domain or has no data.

    Distinct from a failure: the chain treats it as "try the next source".
    """


class RateLimitError(ProviderError):
    """The provider rejected a request due to rate limiting (e.g. HTTP 429)."""


class DataProvider:
    """Interface implemented by every ingestion source.

    One method per data domain in design §5.1. Implementations override only
    the domains they cover; uncovered domains inherit the default
    :class:`NoDataError` behavior so the
    :class:`~app.ingestion.chain.ProviderChain` falls back transparently
    (e.g. Finnhub company news for European tickers).

    Implementations must validate responses before returning (the
    "error-as-data" defense, design §5.3): an empty result raises
    :class:`NoDataError`, a malformed payload raises :class:`ProviderError`.
    """

    name: str

    async def get_universe(self) -> list[dict[str, Any]]:
        """Return the tracked universe (ticker, name, exchange, sector, currency)."""
        raise NoDataError(f"{self.name} does not cover the universe domain")

    async def get_prices(self, ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        """Return daily OHLCV bars for ``ticker`` over ``period`` (one of :data:`PRICE_PERIODS`)."""
        raise NoDataError(f"{self.name} does not cover prices for {ticker}")

    async def get_fundamentals(self, ticker: str) -> dict[str, Any]:
        """Return the quote-level fundamentals snapshot for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover fundamentals for {ticker}")

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        """Return financial statements (income/balance/cashflow) for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover statements for {ticker}")

    async def get_analyst_data(self, ticker: str) -> dict[str, Any]:
        """Return analyst consensus, distribution, and targets for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover analyst data for {ticker}")

    async def get_news(self, ticker: str) -> list[dict[str, Any]]:
        """Return news items for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover news for {ticker}")

    async def get_officers(self, ticker: str) -> list[dict[str, Any]]:
        """Return company officers for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover officers for {ticker}")

    async def get_insider_tx(self, ticker: str) -> list[dict[str, Any]]:
        """Return insider transactions for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover insider transactions for {ticker}")

    async def get_calendar(self, ticker: str) -> dict[str, Any]:
        """Return the earnings calendar entry for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover the calendar for {ticker}")

    async def get_fx_rates(self, pairs: list[str]) -> dict[str, Decimal]:
        """Return daily FX rates for the requested pairs (e.g. ``EURUSD``)."""
        raise NoDataError(f"{self.name} does not cover FX rates")

    async def get_bond_yields(self, series: str) -> list[dict[str, Any]]:
        """Return observations for a bond-yield series (e.g. FRED ``AAA``)."""
        raise NoDataError(f"{self.name} does not cover bond yields")

    async def get_peers(self, ticker: str) -> list[str]:
        """Return peer tickers for ``ticker``."""
        raise NoDataError(f"{self.name} does not cover peers for {ticker}")


# Re-exported for type annotations in provider implementations.
__all__ += ["date", "datetime", "Decimal"]
