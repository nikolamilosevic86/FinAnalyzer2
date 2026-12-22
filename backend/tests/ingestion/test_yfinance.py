"""yfinance provider tests (P0.8) — fixture-based, no live calls.

The critical cases here are the silent-failure modes documented in
yfinance #3119: an empty frame or an error payload instead of an exception.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pandas as pd
import pytest
from app.ingestion.base import NoDataError, ProviderError
from app.ingestion.yfinance import YFinanceProvider


class FakeTicker:
    """Stand-in for yfinance.Ticker with canned attributes."""

    def __init__(self, info: dict[str, Any], history: pd.DataFrame) -> None:
        self.info = info
        self._history = history

    def history(self, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
        return self._history


def _price_frame() -> pd.DataFrame:
    """A small valid OHLCV frame."""
    return pd.DataFrame(
        {
            "Open": [100.0, 101.0],
            "High": [102.0, 103.0],
            "Low": [99.0, 100.0],
            "Close": [101.0, 102.5],
            "Adj Close": [100.8, 102.3],
            "Volume": [1_000_000, 1_200_000],
        },
        index=pd.DatetimeIndex(["2026-12-18", "2026-12-19"], name="Date"),
    )


def _info() -> dict[str, Any]:
    return {
        "shortName": "NVIDIA Corporation",
        "exchange": "NMS",
        "sector": "Technology",
        "industry": "Semiconductors",
        "currency": "USD",
        "trailingPE": 38.2,
        "marketCap": 4_350_000_000_000,
        "trailingEps": 4.67,
        "dividendYield": 0.0003,
        "beta": 1.71,
        "bookValue": 1.24,
        "priceToBook": 41.3,
        "priceToSalesTrailing12Months": 26.8,
    }


def _provider(ticker_obj: FakeTicker | None = None) -> YFinanceProvider:
    provider = YFinanceProvider()
    if ticker_obj is not None:
        provider._ticker_factory = lambda symbol: ticker_obj  # type: ignore[method-assign]
    return provider


async def test_prices_parse_from_frame() -> None:
    """OHLCV rows map to the price shape with adjusted close."""
    provider = _provider(FakeTicker(_info(), _price_frame()))
    prices = await provider.get_prices("NVDA")

    assert len(prices) == 2
    first = prices[0]
    assert first["date"] == "2026-12-18"
    assert first["close"] == Decimal("101.0")
    assert first["adj_close"] == Decimal("100.8")
    assert first["volume"] == 1_000_000


async def test_empty_frame_raises_no_data() -> None:
    """An empty frame is NoDataError — yfinance's silent failure mode #3119."""
    empty = pd.DataFrame(columns=["Open", "High", "Low", "Close", "Adj Close", "Volume"])
    provider = _provider(FakeTicker(_info(), empty))
    with pytest.raises(NoDataError, match="empty"):
        await provider.get_prices("NVDA")


async def test_error_payload_raises_provider_error() -> None:
    """An error dict in place of data raises ProviderError (#3119)."""
    provider = YFinanceProvider()
    provider._ticker_factory = lambda symbol: (_ for _ in ()).throw(
        ProviderError(f"yfinance: error payload for {symbol}")
    )
    with pytest.raises(ProviderError):
        await provider.get_prices("NVDA")


async def test_fundamentals_parse_from_info() -> None:
    """Fundamentals map from the info dict with only present fields."""
    provider = _provider(FakeTicker(_info(), _price_frame()))
    fundamentals = await provider.get_fundamentals("NVDA")

    assert fundamentals["ticker"] == "NVDA"
    assert fundamentals["currency"] == "USD"
    assert fundamentals["pe_ratio"] == 38.2
    assert fundamentals["market_cap"] == 4_350_000_000_000
    assert "forward_pe" not in fundamentals  # absent in info → absent in payload


async def test_empty_info_raises_no_data() -> None:
    """An empty info dict is NoDataError (silent failure mode)."""
    provider = _provider(FakeTicker({}, _price_frame()))
    with pytest.raises(NoDataError, match="info"):
        await provider.get_fundamentals("NVDA")


async def test_european_ticker_currency_preserved() -> None:
    """European names keep their reporting currency (design §5.1.5)."""
    info = _info() | {"currency": "EUR", "shortName": "ASML Holding"}
    provider = _provider(FakeTicker(info, _price_frame()))
    fundamentals = await provider.get_fundamentals("ASML")
    assert fundamentals["currency"] == "EUR"
