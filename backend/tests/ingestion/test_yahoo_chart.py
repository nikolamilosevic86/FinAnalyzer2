"""Yahoo v8 chart provider tests — recorded-shape fixtures, no live calls."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.ingestion.base import NoDataError, ProviderError, RateLimitError
from app.ingestion.yahoo_chart import YahooChartProvider

_FIXTURES = Path(__file__).parent / "fixtures" / "yahoo"
_BASE_URL = "https://query1.finance.yahoo.com"

Handler = Callable[[httpx.Request], httpx.Response]


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((_FIXTURES / name).read_text())
    return data


def _chart() -> dict[str, Any]:
    return _load("chart_nvda_1d.json")


def _provider(handler: Handler) -> YahooChartProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=_BASE_URL)
    return YahooChartProvider(client=client)


def _respond(payload: dict[str, Any], status: int = 200) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    return handler


async def test_prices_parse_chart_payload_into_price_rows() -> None:
    """Valid bars map to the shared price-row shape with Decimal prices."""
    prices = await _provider(_respond(_chart())).get_prices("nvda")

    first = prices[0]
    assert first["ticker"] == "NVDA"
    assert first["date"] == "2026-12-16"
    assert first["open"] == Decimal("180.10000610351562")
    assert first["high"] == Decimal("183.0")
    assert first["low"] == Decimal("179.5")
    assert first["close"] == Decimal("182.41000366210938")
    assert first["volume"] == 151_234_500
    assert isinstance(first["volume"], int)


async def test_prices_drop_bar_with_null_close() -> None:
    """The trailing bar with a null close (incomplete day) is not data."""
    prices = await _provider(_respond(_chart())).get_prices("NVDA")
    assert [row["date"] for row in prices] == ["2026-12-16", "2026-12-17"]


async def test_prices_use_adjclose_indicator_when_present() -> None:
    """adj_close comes from indicators.adjclose, not the raw close."""
    prices = await _provider(_respond(_chart())).get_prices("NVDA")
    assert prices[0]["adj_close"] == Decimal("182.3999938964844")
    assert prices[0]["adj_close"] != prices[0]["close"]


async def test_prices_fall_back_to_close_without_adjclose_indicator() -> None:
    """Without an adjclose series (e.g. FX symbols), adj_close equals close."""
    payload = _chart()
    del payload["chart"]["result"][0]["indicators"]["adjclose"]
    prices = await _provider(_respond(payload)).get_prices("NVDA")
    assert prices[0]["adj_close"] == prices[0]["close"]


async def test_prices_dates_use_exchange_timezone() -> None:
    """A bar stamped 23:30 UTC on a Berlin listing is the next local trading date."""
    payload = _chart()
    result = payload["chart"]["result"][0]
    result["meta"] |= {"exchangeTimezoneName": "Europe/Berlin", "gmtoffset": 3600}
    result["timestamp"][0] = 1797636600  # 2026-12-18 23:30 UTC = 2026-12-19 00:30 CET
    prices = await _provider(_respond(payload)).get_prices("SAP.DE")
    assert prices[0]["date"] == "2026-12-19"


async def test_prices_dates_fall_back_to_gmtoffset_for_unknown_timezone() -> None:
    """An unknown timezone name falls back to meta.gmtoffset seconds."""
    payload = _chart()
    result = payload["chart"]["result"][0]
    result["meta"] |= {"exchangeTimezoneName": "Not/AZone", "gmtoffset": 3600}
    result["timestamp"][0] = 1797636600
    prices = await _provider(_respond(payload)).get_prices("SAP.DE")
    assert prices[0]["date"] == "2026-12-19"


async def test_prices_http_429_raises_rate_limit_error() -> None:
    """HTTP 429 maps to RateLimitError so the chain can back off/fall back."""
    with pytest.raises(RateLimitError, match="yahoo_chart"):
        await _provider(_respond({}, status=429)).get_prices("NVDA")


async def test_prices_other_http_error_raises_provider_error() -> None:
    """Non-200, non-429 statuses are ProviderError (not NoData)."""
    with pytest.raises(ProviderError, match="HTTP 503") as info:
        await _provider(_respond({}, status=503)).get_prices("NVDA")
    assert not isinstance(info.value, (RateLimitError, NoDataError))


async def test_prices_chart_error_raises_no_data() -> None:
    """A chart.error payload (unknown/delisted symbol) is NoDataError."""
    payload = _load("chart_not_found.json")
    with pytest.raises(NoDataError, match="NOPE"):
        await _provider(_respond(payload, status=200)).get_prices("NOPE")


async def test_prices_chart_error_with_404_raises_no_data() -> None:
    """Yahoo returns the chart.error body with HTTP 404 for unknown symbols."""
    payload = _load("chart_not_found.json")
    with pytest.raises(NoDataError):
        await _provider(_respond(payload, status=404)).get_prices("NOPE")


async def test_prices_empty_result_raises_no_data() -> None:
    """An empty result list is NoDataError."""
    payload = {"chart": {"result": [], "error": None}}
    with pytest.raises(NoDataError):
        await _provider(_respond(payload)).get_prices("NVDA")


async def test_prices_all_null_bars_raise_no_data() -> None:
    """A payload whose every close is null carries no data."""
    payload = _chart()
    quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
    quote["close"] = [None, None, None]
    with pytest.raises(NoDataError):
        await _provider(_respond(payload)).get_prices("NVDA")


async def test_prices_transport_error_raises_provider_error() -> None:
    """httpx transport failures become ProviderError."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ProviderError, match="NVDA"):
        await _provider(handler).get_prices("NVDA")


async def test_prices_length_mismatch_raises_provider_error() -> None:
    """Quote arrays shorter than the timestamp array are a schema violation."""
    payload = _chart()
    payload["chart"]["result"][0]["indicators"]["quote"][0]["close"] = [182.41, 183.92]
    with pytest.raises(ProviderError, match="length"):
        await _provider(_respond(payload)).get_prices("NVDA")


async def test_prices_non_numeric_value_raises_provider_error() -> None:
    """A string where a price belongs is a schema violation, not a price."""
    payload = _chart()
    payload["chart"]["result"][0]["indicators"]["quote"][0]["open"][0] = "180.1"
    with pytest.raises(ProviderError, match="numeric"):
        await _provider(_respond(payload)).get_prices("NVDA")


async def test_prices_malformed_json_raises_provider_error() -> None:
    """A non-JSON body is ProviderError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>oops</html>")

    with pytest.raises(ProviderError, match="JSON"):
        await _provider(handler).get_prices("NVDA")


async def test_prices_missing_chart_key_raises_provider_error() -> None:
    """A JSON body without the chart envelope is a schema violation."""
    with pytest.raises(ProviderError) as info:
        await _provider(_respond({"unexpected": True})).get_prices("NVDA")
    assert not isinstance(info.value, NoDataError)


async def test_prices_request_sends_browser_user_agent_and_daily_range() -> None:
    """The request uses query1's v8 chart path, a 1y/1d window, and a UA header."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_chart())

    await _provider(handler).get_prices("NVDA")

    request = seen[0]
    assert request.url.host == "query1.finance.yahoo.com"
    assert request.url.path == "/v8/finance/chart/NVDA"
    assert request.url.params["range"] == "1y"
    assert request.url.params["interval"] == "1d"
    assert request.headers["User-Agent"].startswith("Mozilla/5.0")


async def test_prices_reject_symbol_with_path_characters() -> None:
    """Symbols are validated before being placed in the URL path."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    with pytest.raises(ProviderError, match="symbol"):
        await _provider(handler).get_prices("../v7/finance")


async def test_fx_rates_return_latest_close_per_pair() -> None:
    """Each pair maps to SYMBOL=X and returns the latest non-null close."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        payload = _chart()
        quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
        quote["close"] = [1.04, 1.05, None] if "EURUSD" in request.url.path else [1.26, None, 1.27]
        return httpx.Response(200, json=payload)

    rates = await _provider(handler).get_fx_rates(["EURUSD", "GBPUSD"])

    assert seen == ["/v8/finance/chart/EURUSD=X", "/v8/finance/chart/GBPUSD=X"]
    assert rates == {"EURUSD": Decimal("1.05"), "GBPUSD": Decimal("1.27")}


async def test_fx_rates_omit_pairs_without_data() -> None:
    """A pair with no data is omitted (the sync layer reports it as missing)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "SEKUSD" in request.url.path:
            return httpx.Response(404, json=_load("chart_not_found.json"))
        return httpx.Response(200, json=_chart())

    rates = await _provider(handler).get_fx_rates(["EURUSD", "SEKUSD"])
    assert set(rates) == {"EURUSD"}


async def test_fx_rates_no_pair_with_data_raises_no_data() -> None:
    """If no pair yields a rate the whole call is NoDataError."""
    payload = _load("chart_not_found.json")
    with pytest.raises(NoDataError):
        await _provider(_respond(payload, status=404)).get_fx_rates(["EURUSD"])


async def test_fx_rates_rate_limit_propagates() -> None:
    """A 429 during FX fetch is not swallowed as missing data."""
    with pytest.raises(RateLimitError):
        await _provider(_respond({}, status=429)).get_fx_rates(["EURUSD"])


def _dividend_chart() -> dict[str, Any]:
    return _load("chart_ko_div.json")


async def test_dividends_parse_events_into_dated_amounts() -> None:
    """chart.events.dividends maps to chronological {date, amount: Decimal} rows."""
    dividends = await _provider(_respond(_dividend_chart())).get_dividends("ko")

    assert dividends == [
        {"date": "2025-12-17", "amount": Decimal("0.485")},
        {"date": "2026-03-16", "amount": Decimal("0.485")},
        {"date": "2026-06-16", "amount": Decimal("0.51")},
        {"date": "2026-09-16", "amount": Decimal("0.51")},
    ]


async def test_dividends_request_one_year_with_div_events() -> None:
    """The request asks the v8 chart endpoint for 1y/1d bars with dividend events."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_dividend_chart())

    await _provider(handler).get_dividends("KO")

    request = seen[0]
    assert request.url.path == "/v8/finance/chart/KO"
    assert request.url.params["range"] == "1y"
    assert request.url.params["interval"] == "1d"
    assert request.url.params["events"] == "div"
    assert request.headers["User-Agent"].startswith("Mozilla/5.0")


async def test_dividends_empty_when_no_events() -> None:
    """A chart without dividend events means no dividend paid — an empty list."""
    assert await _provider(_respond(_chart())).get_dividends("NVDA") == []


async def test_dividends_http_429_raises_rate_limit_error() -> None:
    """HTTP 429 maps to RateLimitError, like get_prices."""
    with pytest.raises(RateLimitError):
        await _provider(_respond({}, status=429)).get_dividends("KO")


async def test_dividends_chart_error_raises_no_data() -> None:
    """Unknown symbols (chart.error) are NoDataError."""
    payload = _load("chart_not_found.json")
    with pytest.raises(NoDataError):
        await _provider(_respond(payload, status=404)).get_dividends("NOPE")


async def test_dividends_non_numeric_amount_raises_provider_error() -> None:
    """A dividend amount that is not a finite number is a schema violation."""
    payload = _dividend_chart()
    events = payload["chart"]["result"][0]["events"]["dividends"]
    next(iter(events.values()))["amount"] = "0.51"
    with pytest.raises(ProviderError, match="dividend"):
        await _provider(_respond(payload)).get_dividends("KO")


async def test_dividends_malformed_events_raise_provider_error() -> None:
    """A dividends block that is not a mapping is a schema violation."""
    payload = _dividend_chart()
    payload["chart"]["result"][0]["events"]["dividends"] = [0.51]
    with pytest.raises(ProviderError, match="dividend"):
        await _provider(_respond(payload)).get_dividends("KO")


async def test_prices_default_to_one_year_and_accept_a_longer_period() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params["range"])
        return httpx.Response(200, json=_chart())

    provider = _provider(handler)
    await provider.get_prices("NVDA")
    await provider.get_prices("NVDA", period="10y")

    assert seen == ["1y", "10y"]


async def test_prices_reject_an_unsupported_period() -> None:
    with pytest.raises(ProviderError):
        await _provider(_respond(_chart())).get_prices("NVDA", period="1; drop table")


def _monthly_chart() -> dict[str, Any]:
    """Monthly ``range=max`` chart shape with dividend and split events (UTC month starts)."""
    stamps = [1_577_836_800, 1_580_515_200, 1_583_020_800, 1_583_020_800 + 86_400 * 10]
    return {
        "chart": {
            "result": [
                {
                    "meta": {"exchangeTimezoneName": "UTC", "dataGranularity": "1mo"},
                    "timestamp": stamps,
                    "indicators": {
                        "quote": [
                            {
                                "open": [10.0, 11.0, 12.0, 12.5],
                                "high": [11.0, 12.5, 13.0, 13.0],
                                "low": [9.0, 10.0, 11.0, 12.0],
                                "close": [10.5, 12.0, None, 12.8],
                                "volume": [100, 100, 100, 50],
                            }
                        ],
                        "adjclose": [{"adjclose": [9.5, 11.0, None, 12.8]}],
                    },
                    "events": {
                        "dividends": {"1": {"amount": 0.25, "date": 1_580_601_600}},
                        "splits": {
                            "2": {"date": 1_581_000_000, "numerator": 4.0, "denominator": 1.0}
                        },
                    },
                }
            ],
            "error": None,
        }
    }


async def test_monthly_history_returns_month_bars_dividends_and_splits() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json=_monthly_chart())

    history = await _provider(handler).get_monthly_history("aapl")

    # range=max silently downgrades long histories to 3mo/1wk bars; explicit bounds do not.
    assert seen["interval"] == "1mo"
    assert seen["events"] == "div,split"
    assert "range" not in seen
    assert seen["period1"] == "631152000"  # 1990-01-01
    assert int(seen["period2"]) > 1_700_000_000
    assert [bar["month"].isoformat() for bar in history["bars"]] == [
        "2020-01-01",
        "2020-02-01",
        "2020-03-01",
    ]
    february = history["bars"][1]
    assert february["close"] == 12.0
    assert february["adj_close"] == 11.0
    assert february["dividend"] == 0.25
    # The intra-month duplicate of the latest bar wins over the null month start.
    assert history["bars"][2]["close"] == 12.8
    assert history["splits"] == [{"date": date(2020, 2, 6), "ratio": 4.0}]


async def test_monthly_history_rejects_a_malformed_split_event() -> None:
    payload = _monthly_chart()
    payload["chart"]["result"][0]["events"]["splits"]["2"]["denominator"] = 0
    with pytest.raises(ProviderError):
        await _provider(_respond(payload)).get_monthly_history("AAPL")


async def test_monthly_history_rejects_downgraded_granularity() -> None:
    """Quarterly bars keyed by month would silently skew every monthly feature."""
    payload = _monthly_chart()
    payload["chart"]["result"][0]["meta"]["dataGranularity"] = "3mo"
    with pytest.raises(ProviderError):
        await _provider(_respond(payload)).get_monthly_history("AAPL")
