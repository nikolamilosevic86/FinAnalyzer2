"""yfinance provider: prices, fundamentals, EU coverage (design §5.1).

yfinance is an unofficial scraper of Yahoo endpoints — it fails silently and
often (§5.1.3). Every method therefore validates responses ("error-as-data"
defense, §5.3): an empty frame or empty info dict raises :class:`NoDataError`
rather than propagating a silently-empty result.

yfinance raises its own exception types (``YFRateLimitError`` and arbitrary
network/parse errors). Callers (sync jobs, the provider chain) only handle the
:class:`ProviderError` hierarchy, so every yfinance call is wrapped: rate limits
become :class:`RateLimitError`, anything else becomes :class:`ProviderError`.
yfinance is synchronous network I/O, so it runs in a worker thread via
:func:`asyncio.to_thread` to keep the event loop responsive.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from decimal import Decimal
from typing import Any, TypeVar

import yfinance as yf
from yfinance.exceptions import YFRateLimitError

from app.ingestion.base import (
    PRICE_PERIODS,
    DataProvider,
    NoDataError,
    ProviderError,
    RateLimitError,
)
from app.ingestion.ratelimit import RateLimiter

_T = TypeVar("_T")

# Empirically safe sustained rate for Yahoo endpoints (design §5.1.1).
_CALLS_PER_SECOND = 1.5


def _to_decimal(value: Any) -> Decimal | None:
    """Convert a frame cell to Decimal; NaN/None become ``None``.

    Yahoo emits NaN for the current incomplete trading day on non-US
    listings — those cells must not enter the store as ``Decimal('NaN')``
    (which poisons ``max()``/``min()`` and every derived indicator).
    """
    if value is None:
        return None
    number = Decimal(str(value))
    if number.is_nan():
        return None
    return number


def _finite_number(value: Any) -> float | None:
    """Return ``value`` as a finite float, or ``None`` if it is not a real number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _dividend_yield_fraction(info: dict[str, Any]) -> float | None:
    """Derive the dividend yield as a decimal fraction (0.004 = 0.4 %).

    Yahoo's ``dividendYield`` switched to percent units (0.41 means 0.41 %), so
    it is never used. Preference order:

    1. ``dividendRate / price`` (annual dividend per share over
       ``currentPrice``, else ``regularMarketPrice``) when both are positive.
    2. ``trailingAnnualDividendYield``, which Yahoo reports as a fraction.

    Args:
        info: The yfinance ``Ticker.info`` dict.

    Returns:
        Annual dividend yield as a decimal fraction, or ``None`` if unavailable.
    """
    rate = _finite_number(info.get("dividendRate"))
    price = _finite_number(info.get("currentPrice"))
    if price is None or price <= 0:
        price = _finite_number(info.get("regularMarketPrice"))
    if rate is not None and rate > 0 and price is not None and price > 0:
        return rate / price
    trailing = _finite_number(info.get("trailingAnnualDividendYield"))
    if trailing is not None and trailing >= 0:
        return trailing
    return None


class YFinanceProvider(DataProvider):
    """Yahoo Finance source for prices, fundamentals, and EU-coverage domains."""

    name = "yfinance"

    def __init__(self) -> None:
        """Create the provider with the Yahoo-safe rate limit."""
        self._limiter = RateLimiter(rate_per_second=_CALLS_PER_SECOND)
        self._ticker_factory = yf.Ticker

    def _ticker(self, symbol: str) -> Any:
        """Return a yfinance Ticker for ``symbol``."""
        return self._ticker_factory(symbol)

    async def _run(self, ticker: str, work: Callable[[], _T]) -> _T:
        """Rate-limit, then run blocking yfinance ``work`` off the event loop.

        Args:
            ticker: Symbol being fetched (used only in error messages).
            work: Synchronous callable performing the yfinance call and parsing.

        Returns:
            Whatever ``work`` returns.

        Raises:
            RateLimitError: yfinance reported a rate limit (``YFRateLimitError``).
            ProviderError: Any other failure; :class:`ProviderError` subclasses
                raised by ``work`` (including :class:`NoDataError`) pass through.
        """
        await self._limiter.acquire()
        try:
            return await asyncio.to_thread(work)
        except ProviderError:
            raise
        except YFRateLimitError as exc:
            raise RateLimitError(f"{self.name}: rate limited fetching {ticker}") from exc
        except Exception as exc:
            message = f"{self.name}: {type(exc).__name__} fetching {ticker}"
            raise ProviderError(message) from exc

    async def get_prices(self, ticker: str, period: str = "1y") -> list[dict[str, Any]]:
        """Return daily OHLCV bars for ``ticker`` (default one year; ``period`` up to 10y/max).

        Rows with NaN prices (Yahoo emits them for the current incomplete
        trading day on non-US listings) are dropped — a NaN bar is not data
        and would poison the store and every derived indicator.

        Raises:
            NoDataError: The returned frame is empty (silent failure mode).
            RateLimitError: Yahoo rate-limited the request.
            ProviderError: Any other yfinance/network/parse failure.
        """
        if period not in PRICE_PERIODS:
            raise ProviderError(f"{self.name}: unsupported period {period!r}")
        return await self._run(ticker, lambda: self._fetch_prices(ticker, period))

    def _fetch_prices(self, ticker: str, period: str) -> list[dict[str, Any]]:
        """Blocking body of :meth:`get_prices` (runs in a worker thread)."""
        frame = self._ticker(ticker).history(period=period, interval="1d")
        if frame is None or frame.empty:
            raise NoDataError(f"yfinance: empty price frame for {ticker}")
        prices: list[dict[str, Any]] = []
        for index, row in frame.iterrows():
            close = _to_decimal(row["Close"])
            if close is None:
                continue  # NaN/None bar — incomplete trading day
            prices.append(
                {
                    "ticker": ticker.upper(),
                    "date": index.date().isoformat(),
                    "open": _to_decimal(row["Open"]),
                    "high": _to_decimal(row["High"]),
                    "low": _to_decimal(row["Low"]),
                    "close": close,
                    "adj_close": _to_decimal(
                        row["Adj Close"] if "Adj Close" in row else row["Close"]
                    ),
                    "volume": int(row["Volume"]),
                }
            )
        if not prices:
            raise NoDataError(f"yfinance: all price rows NaN for {ticker}")
        return prices

    async def get_fundamentals(self, ticker: str) -> dict[str, Any]:
        """Return the quote-level fundamentals snapshot for ``ticker``.

        Only fields present in the ``info`` dict are included; absent fields
        are omitted (the service layer renders them as N/A with reason).
        ``dividend_yield`` is a decimal fraction derived by
        :func:`_dividend_yield_fraction` (never Yahoo's percent-unit
        ``dividendYield``).

        Raises:
            NoDataError: The ``info`` dict is empty (silent failure mode).
            RateLimitError: Yahoo rate-limited the request.
            ProviderError: No currency reported, or any other yfinance failure.
        """
        info = await self._run(ticker, lambda: self._fetch_info(ticker))

        field_map = {
            "shortName": "name",
            "exchange": "exchange",
            "sector": "sector",
            "industry": "industry",
            "currency": "currency",
            "trailingPE": "pe_ratio",
            "forwardPE": "forward_pe",
            "priceToBook": "pb_ratio",
            "priceToSalesTrailing12Months": "ps_ratio",
            "trailingEps": "eps_ttm",
            "beta": "beta",
            "marketCap": "market_cap",
            "bookValue": "book_value",
        }
        payload: dict[str, Any] = {"ticker": ticker.upper(), "source": "yfinance"}
        for source_key, target_key in field_map.items():
            if source_key in info and info[source_key] is not None:
                payload[target_key] = info[source_key]
        dividend_yield = _dividend_yield_fraction(info)
        if dividend_yield is not None:
            payload["dividend_yield"] = dividend_yield
        if "currency" not in payload:
            # Unknown currency would break display rules (§5.1.5).
            raise ProviderError(f"yfinance: no currency reported for {ticker}")
        return payload

    def _fetch_info(self, ticker: str) -> dict[str, Any]:
        """Blocking ``Ticker.info`` lookup (runs in a worker thread).

        Raises:
            NoDataError: The ``info`` dict is empty (silent failure mode).
        """
        info = self._ticker(ticker).info
        if not info:
            raise NoDataError(f"yfinance: empty info for {ticker}")
        return dict(info)
