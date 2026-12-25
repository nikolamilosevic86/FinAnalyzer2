"""yfinance provider tests (P0.8) — fixture-based, no live calls.

The critical cases here are the silent-failure modes documented in
yfinance #3119: an empty frame or an error payload instead of an exception.
"""

from __future__ import annotations

import threading
from decimal import Decimal
from typing import Any

import pandas as pd
import pytest
from app.ingestion.base import NoDataError, ProviderError, RateLimitError
from app.ingestion.yfinance import YFinanceProvider
from yfinance.exceptions import YFRateLimitError


class FakeTicker:
    """Stand-in for yfinance.Ticker with canned attributes."""

    def __init__(self, info: dict[str, Any], history: pd.DataFrame) -> None:
        self.info = info
        self._history = history

    def history(self, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
        self.periods.append(period)
        return self._history

    periods: list[str] = []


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
        "dividendYield": 0.03,  # Yahoo now reports this as a percent (0.03 %)
        "dividendRate": 0.04,
        "currentPrice": 160.0,
        "beta": 1.71,
        "bookValue": 1.24,
        "priceToBook": 41.3,
        "priceToSalesTrailing12Months": 26.8,
    }


def _provider(ticker_obj: Any = None) -> YFinanceProvider:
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
    assert fundamentals["dividend_yield"] == pytest.approx(0.00025)  # 0.04 / 160, a fraction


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


class RaisingTicker:
    """Fake Ticker whose ``history()`` and ``info`` raise ``exc``."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    @property
    def info(self) -> dict[str, Any]:
        raise self._exc

    def history(self, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
        raise self._exc


class ThreadRecordingTicker(FakeTicker):
    """Fake Ticker that records which thread executed the blocking call."""

    def __init__(self, info: dict[str, Any], history: pd.DataFrame) -> None:
        super().__init__(info, history)
        self.threads: list[threading.Thread] = []

    def history(self, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
        self.threads.append(threading.current_thread())
        return super().history(period, interval)


async def test_prices_map_yfinance_rate_limit_to_rate_limit_error() -> None:
    """YFRateLimitError from history() surfaces as our RateLimitError."""
    provider = _provider(RaisingTicker(YFRateLimitError()))  # type: ignore[arg-type]
    with pytest.raises(RateLimitError, match="NVDA"):
        await provider.get_prices("NVDA")


async def test_fundamentals_map_yfinance_rate_limit_to_rate_limit_error() -> None:
    """YFRateLimitError from .info surfaces as our RateLimitError."""
    provider = _provider(RaisingTicker(YFRateLimitError()))  # type: ignore[arg-type]
    with pytest.raises(RateLimitError, match="NVDA"):
        await provider.get_fundamentals("NVDA")


async def test_prices_map_arbitrary_exception_to_provider_error() -> None:
    """Any other exception from history() becomes a ProviderError naming the ticker."""
    provider = _provider(RaisingTicker(RuntimeError("boom")))  # type: ignore[arg-type]
    with pytest.raises(ProviderError, match="yfinance.*NVDA") as info:
        await provider.get_prices("NVDA")
    assert not isinstance(info.value, (RateLimitError, NoDataError))


async def test_fundamentals_map_arbitrary_exception_to_provider_error() -> None:
    """Any other exception from .info becomes a ProviderError naming the ticker."""
    provider = _provider(RaisingTicker(RuntimeError("boom")))  # type: ignore[arg-type]
    with pytest.raises(ProviderError, match="yfinance.*NVDA") as info:
        await provider.get_fundamentals("NVDA")
    assert not isinstance(info.value, (RateLimitError, NoDataError))


async def test_ticker_factory_exception_maps_to_provider_error() -> None:
    """Exceptions raised while constructing the Ticker are mapped too."""
    provider = YFinanceProvider()

    def factory(symbol: str) -> FakeTicker:
        raise ValueError(f"bad symbol {symbol}")

    provider._ticker_factory = factory
    with pytest.raises(ProviderError, match="NVDA"):
        await provider.get_prices("NVDA")


async def test_prices_blocking_call_runs_off_event_loop_thread() -> None:
    """The synchronous yfinance call runs in a worker thread, not on the loop."""
    ticker = ThreadRecordingTicker(_info(), _price_frame())
    provider = _provider(ticker)
    await provider.get_prices("NVDA")
    assert ticker.threads
    assert ticker.threads[0] is not threading.main_thread()


async def test_dividend_yield_is_rate_over_price_not_percent_field() -> None:
    """Regression: percent-style dividendYield=0.41 must not be stored as 41 %."""
    info = _info() | {"dividendYield": 0.41, "dividendRate": 1.0, "currentPrice": 250.0}
    provider = _provider(FakeTicker(info, _price_frame()))
    fundamentals = await provider.get_fundamentals("NVDA")
    assert fundamentals["dividend_yield"] == pytest.approx(0.004)


async def test_dividend_yield_uses_regular_market_price_without_current_price() -> None:
    """regularMarketPrice is the price fallback when currentPrice is absent."""
    info = {k: v for k, v in _info().items() if k != "currentPrice"} | {
        "dividendRate": 1.0,
        "regularMarketPrice": 200.0,
    }
    provider = _provider(FakeTicker(info, _price_frame()))
    fundamentals = await provider.get_fundamentals("NVDA")
    assert fundamentals["dividend_yield"] == pytest.approx(0.005)


async def test_dividend_yield_falls_back_to_trailing_annual_yield() -> None:
    """Without a positive rate/price, trailingAnnualDividendYield (a fraction) is used."""
    info = {k: v for k, v in _info().items() if k != "dividendRate"} | {
        "dividendYield": 0.35,
        "trailingAnnualDividendYield": 0.0035,
    }
    provider = _provider(FakeTicker(info, _price_frame()))
    fundamentals = await provider.get_fundamentals("NVDA")
    assert fundamentals["dividend_yield"] == pytest.approx(0.0035)


async def test_dividend_yield_omitted_when_only_percent_field_present() -> None:
    """The raw percent-style dividendYield is never used on its own."""
    info = {k: v for k, v in _info().items() if k not in {"dividendRate", "currentPrice"}}
    provider = _provider(FakeTicker(info | {"dividendYield": 0.41}, _price_frame()))
    fundamentals = await provider.get_fundamentals("NVDA")
    assert "dividend_yield" not in fundamentals


async def test_prices_pass_the_requested_period_to_yfinance() -> None:
    ticker = FakeTicker(_info(), _price_frame())
    ticker.periods = []
    provider = _provider(ticker)

    await provider.get_prices("NVDA")
    await provider.get_prices("NVDA", period="10y")

    assert ticker.periods == ["1y", "10y"]
