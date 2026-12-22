"""yfinance provider: prices, fundamentals, EU coverage (design §5.1).

yfinance is an unofficial scraper of Yahoo endpoints — it fails silently and
often (§5.1.3). Every method therefore validates responses ("error-as-data"
defense, §5.3): an empty frame or empty info dict raises :class:`NoDataError`
rather than propagating a silently-empty result.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import yfinance as yf

from app.ingestion.base import DataProvider, NoDataError, ProviderError
from app.ingestion.ratelimit import RateLimiter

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

    async def get_prices(self, ticker: str) -> list[dict[str, Any]]:
        """Return daily OHLCV bars for ``ticker``.

        Rows with NaN prices (Yahoo emits them for the current incomplete
        trading day on non-US listings) are dropped — a NaN bar is not data
        and would poison the store and every derived indicator.

        Raises:
            NoDataError: The returned frame is empty (silent failure mode).
        """
        await self._limiter.acquire()
        frame = self._ticker(ticker).history(period="1y", interval="1d")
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

        Raises:
            NoDataError: The ``info`` dict is empty (silent failure mode).
        """
        await self._limiter.acquire()
        info = self._ticker(ticker).info
        if not info:
            raise NoDataError(f"yfinance: empty info for {ticker}")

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
            "dividendYield": "dividend_yield",
            "beta": "beta",
            "marketCap": "market_cap",
            "bookValue": "book_value",
        }
        payload: dict[str, Any] = {"ticker": ticker.upper(), "source": "yfinance"}
        for source_key, target_key in field_map.items():
            if source_key in info and info[source_key] is not None:
                payload[target_key] = info[source_key]
        if "currency" not in payload:
            # Unknown currency would break display rules (§5.1.5).
            raise ProviderError(f"yfinance: no currency reported for {ticker}")
        return payload
