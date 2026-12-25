"""Yahoo quoteSummary provider tests — recorded-shape fixtures only, no live network."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.ingestion.base import NoDataError, ProviderError, RateLimitError
from app.ingestion.yahoo_quote import YahooQuoteProvider
from app.sync.domains import _validate_distribution

_FIXTURES = Path(__file__).parent / "fixtures" / "yahoo"
_BASE_URL = "https://query1.finance.yahoo.com"
_CRUMB = "LYKAYNt7XNa"


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((_FIXTURES / name).read_text())
    return data


def _aapl() -> dict[str, Any]:
    return _load("quote_summary_aapl.json")


class FakeYahoo:
    """Scriptable Yahoo double: records requests and serves cookie/crumb/summary."""

    def __init__(
        self,
        summaries: list[httpx.Response] | None = None,
        crumbs: list[str] | None = None,
    ) -> None:
        self.requests: list[httpx.Request] = []
        self._summaries = list(summaries or [])
        self._crumbs = list(crumbs or [_CRUMB])
        self.crumb_calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.url.host == "fc.yahoo.com":
            return httpx.Response(404, headers={"set-cookie": "A3=abc; Path=/"})
        if path == "/v1/test/getcrumb":
            crumb = self._crumbs[min(self.crumb_calls, len(self._crumbs) - 1)]
            self.crumb_calls += 1
            return httpx.Response(200, text=crumb)
        assert path.startswith("/v10/finance/quoteSummary/")
        if len(self._summaries) > 1:
            return self._summaries.pop(0)
        return self._summaries[0]

    @property
    def summary_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if "/quoteSummary/" in r.url.path]


def _ok(payload: dict[str, Any] | None = None) -> httpx.Response:
    return httpx.Response(200, json=payload if payload is not None else _aapl())


def _provider(handler: Callable[[httpx.Request], httpx.Response]) -> YahooQuoteProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=_BASE_URL)
    return YahooQuoteProvider(client=client, calls_per_second=1000.0)


@pytest.mark.asyncio
async def test_handshake_orders_cookie_then_crumb_then_summary_with_crumb_param() -> None:
    fake = FakeYahoo([_ok()])
    await _provider(fake).get_analyst_data("AAPL")

    hosts_paths = [(r.url.host, r.url.path) for r in fake.requests]
    assert hosts_paths == [
        ("fc.yahoo.com", "/"),
        ("query1.finance.yahoo.com", "/v1/test/getcrumb"),
        ("query1.finance.yahoo.com", "/v10/finance/quoteSummary/AAPL"),
    ]
    summary = fake.summary_requests[0]
    assert summary.url.params["crumb"] == _CRUMB
    assert set(summary.url.params["modules"].split(",")) == {
        "recommendationTrend",
        "financialData",
        "defaultKeyStatistics",
        "summaryDetail",
    }
    assert all(r.headers["user-agent"] == "Mozilla/5.0" for r in fake.requests)


@pytest.mark.asyncio
async def test_crumb_is_reused_across_symbols() -> None:
    fake = FakeYahoo([_ok()])
    provider = _provider(fake)
    await provider.get_analyst_data("AAPL")
    await provider.get_analyst_data("MSFT")

    assert fake.crumb_calls == 1
    assert len(fake.summary_requests) == 2


@pytest.mark.asyncio
async def test_invalid_crumb_triggers_exactly_one_refresh_then_succeeds() -> None:
    bad = httpx.Response(200, json=_load("quote_summary_invalid_crumb.json"))
    fake = FakeYahoo([bad, _ok()], crumbs=["stale", "fresh"])
    data = await _provider(fake).get_analyst_data("AAPL")

    assert data["mean_target"] == pytest.approx(251.25)
    assert fake.crumb_calls == 2
    assert [r.url.params["crumb"] for r in fake.summary_requests] == ["stale", "fresh"]


@pytest.mark.asyncio
async def test_http_401_also_refreshes_crumb() -> None:
    fake = FakeYahoo([httpx.Response(401, text="Unauthorized"), _ok()], crumbs=["a", "b"])
    await _provider(fake).get_analyst_data("AAPL")

    assert fake.crumb_calls == 2


@pytest.mark.asyncio
async def test_crumb_rejected_twice_raises_provider_error_without_third_attempt() -> None:
    bad = httpx.Response(200, json=_load("quote_summary_invalid_crumb.json"))
    fake = FakeYahoo([bad], crumbs=["a", "b"])
    with pytest.raises(ProviderError) as info:
        await _provider(fake).get_analyst_data("AAPL")

    assert not isinstance(info.value, NoDataError)
    assert fake.crumb_calls == 2
    assert len(fake.summary_requests) == 2


@pytest.mark.asyncio
async def test_concurrent_calls_share_one_crumb_fetch() -> None:
    fake = FakeYahoo([_ok()])
    provider = _provider(fake)
    results = await asyncio.gather(*(provider.get_analyst_data(s) for s in ("A", "B", "C", "D")))

    assert len(results) == 4
    assert fake.crumb_calls == 1
    assert len([r for r in fake.requests if r.url.host == "fc.yahoo.com"]) == 1


@pytest.mark.asyncio
async def test_concurrent_rejections_share_one_crumb_refresh() -> None:
    bad = httpx.Response(200, json=_load("quote_summary_invalid_crumb.json"))

    class Scripted(FakeYahoo):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if "/quoteSummary/" in request.url.path:
                self.requests.append(request)
                return _ok() if request.url.params["crumb"] == "fresh" else bad
            return super().__call__(request)

    fake = Scripted(crumbs=["stale", "fresh"])
    provider = _provider(fake)
    await asyncio.gather(*(provider.get_analyst_data(s) for s in ("A", "B", "C")))

    assert fake.crumb_calls == 2


@pytest.mark.asyncio
async def test_analyst_data_matches_sync_shape_and_validates() -> None:
    data = await _provider(FakeYahoo([_ok()])).get_analyst_data("aapl")

    _validate_distribution("AAPL", data)
    assert data["ticker"] == "AAPL"
    assert data["distribution"] == {
        "strong_buy": 6,
        "buy": 20,
        "hold": 12,
        "sell": 3,
        "strong_sell": 3,
    }
    assert data["period"] == "0m"
    assert data["mean_target"] == pytest.approx(251.25)
    assert data["analyst_count"] == 44
    assert data["source"] == "yahoo_quote"
    assert [h["period"] for h in data["history"]] == ["-1m", "-2m", "-3m"]
    assert data["history"][0]["strong_buy"] == 5


@pytest.mark.asyncio
async def test_analyst_data_with_empty_trend_but_targets_keeps_empty_distribution() -> None:
    payload = _aapl()
    payload["quoteSummary"]["result"][0]["recommendationTrend"]["trend"] = []
    data = await _provider(FakeYahoo([_ok(payload)])).get_analyst_data("AAPL")

    _validate_distribution("AAPL", data)
    assert data["distribution"] == {}
    assert data["history"] == []
    assert data["mean_target"] == pytest.approx(251.25)
    assert data["analyst_count"] == 44


@pytest.mark.asyncio
async def test_analyst_data_with_empty_trend_and_no_targets_is_no_data() -> None:
    with pytest.raises(NoDataError):
        await _provider(FakeYahoo([_ok(_load("quote_summary_empty_trend.json"))])).get_analyst_data(
            "X"
        )


@pytest.mark.asyncio
async def test_all_zero_current_bucket_is_not_a_distribution() -> None:
    payload = _aapl()
    result = payload["quoteSummary"]["result"][0]
    result["recommendationTrend"]["trend"][0] = {
        "period": "0m",
        "strongBuy": 0,
        "buy": 0,
        "hold": 0,
        "sell": 0,
        "strongSell": 0,
    }
    data = await _provider(FakeYahoo([_ok(payload)])).get_analyst_data("AAPL")
    assert data["distribution"] == {}


@pytest.mark.asyncio
async def test_non_finite_and_non_numeric_values_are_dropped() -> None:
    payload = _aapl()
    result = payload["quoteSummary"]["result"][0]
    result["financialData"]["targetMeanPrice"] = {"raw": float("nan")}
    result["financialData"]["numberOfAnalystOpinions"] = {"raw": "many"}
    result["summaryDetail"]["trailingPE"] = {"raw": float("inf")}
    result["summaryDetail"]["beta"] = {"raw": True}
    result["recommendationTrend"]["trend"][0]["buy"] = None
    body = json.dumps(payload, allow_nan=True)
    response = httpx.Response(200, content=body, headers={"content-type": "application/json"})
    provider = _provider(FakeYahoo([response]))

    with pytest.raises(NoDataError):
        await provider.get_analyst_data("AAPL")
    quote = await provider.get_quote("AAPL")

    assert "target_mean_price" not in quote
    assert "analyst_count" not in quote
    assert "trailing_pe" not in quote
    assert "beta" not in quote
    assert quote["forward_pe"] == pytest.approx(31.8)


@pytest.mark.asyncio
async def test_quote_maps_fields_and_keeps_dividend_yield_as_fraction() -> None:
    quote = await _provider(FakeYahoo([_ok()])).get_quote("AAPL")

    assert quote == {
        "ticker": "AAPL",
        "market_cap": 3.51e12,
        "shares_outstanding": 1.51e10,
        "forward_pe": 31.8,
        "trailing_pe": 38.1,
        "beta": 1.24,
        "book_value": 4.4,
        "price_to_book": 52.8,
        "trailing_eps": 6.1,
        "forward_eps": 7.3,
        "dividend_yield": 0.0031,
        "target_mean_price": 251.25,
        "recommendation_mean": 2.1,
        "analyst_count": 44,
    }


@pytest.mark.asyncio
async def test_quote_omits_absent_fields() -> None:
    payload = _aapl()
    result = payload["quoteSummary"]["result"][0]
    del result["summaryDetail"]["dividendYield"]
    del result["defaultKeyStatistics"]
    quote = await _provider(FakeYahoo([_ok(payload)])).get_quote("AAPL")

    assert "dividend_yield" not in quote
    assert "book_value" not in quote
    assert quote["market_cap"] == 3.51e12


@pytest.mark.asyncio
async def test_quote_with_nothing_usable_is_no_data() -> None:
    payload: dict[str, Any] = {"quoteSummary": {"result": [{}], "error": None}}
    with pytest.raises(NoDataError):
        await _provider(FakeYahoo([_ok(payload)])).get_quote("AAPL")


@pytest.mark.asyncio
async def test_second_method_is_served_from_cache_with_one_summary_request() -> None:
    fake = FakeYahoo([_ok()])
    provider = _provider(fake)
    await provider.get_analyst_data("AAPL")
    await provider.get_quote("AAPL")

    assert len(fake.summary_requests) == 1


@pytest.mark.asyncio
async def test_cache_expires_after_ttl() -> None:
    now = [1000.0]
    fake = FakeYahoo([_ok()])
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake), base_url=_BASE_URL)
    provider = YahooQuoteProvider(client=client, calls_per_second=1000.0, clock=lambda: now[0])
    await provider.get_quote("AAPL")
    now[0] += 61.0
    await provider.get_quote("AAPL")

    assert len(fake.summary_requests) == 2


@pytest.mark.asyncio
async def test_rate_limit_maps_to_rate_limit_error() -> None:
    fake = FakeYahoo([httpx.Response(429, text="Too Many Requests")])
    with pytest.raises(RateLimitError):
        await _provider(fake).get_quote("AAPL")


@pytest.mark.asyncio
async def test_rate_limit_on_crumb_endpoint_maps_to_rate_limit_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "fc.yahoo.com":
            return httpx.Response(404)
        return httpx.Response(429, text="Too Many Requests")

    with pytest.raises(RateLimitError):
        await _provider(handler).get_quote("AAPL")


@pytest.mark.asyncio
async def test_not_found_payload_is_no_data() -> None:
    response = httpx.Response(404, json=_load("quote_summary_not_found.json"))
    with pytest.raises(NoDataError):
        await _provider(FakeYahoo([response])).get_analyst_data("ZZZZ")


@pytest.mark.asyncio
async def test_bare_http_404_is_no_data() -> None:
    with pytest.raises(NoDataError):
        await _provider(FakeYahoo([httpx.Response(404, text="Not Found")])).get_quote("ZZZZ")


@pytest.mark.asyncio
@pytest.mark.parametrize("body", ["<html>oops</html>", "not json"])
async def test_malformed_json_is_provider_error(body: str) -> None:
    with pytest.raises(ProviderError) as info:
        await _provider(FakeYahoo([httpx.Response(200, text=body)])).get_quote("AAPL")
    assert not isinstance(info.value, NoDataError | RateLimitError)


@pytest.mark.asyncio
async def test_unexpected_schema_is_provider_error() -> None:
    with pytest.raises(ProviderError):
        await _provider(FakeYahoo([_ok({"quoteSummary": "nope"})])).get_quote("AAPL")


@pytest.mark.asyncio
async def test_server_error_is_provider_error() -> None:
    with pytest.raises(ProviderError):
        await _provider(FakeYahoo([httpx.Response(500, text="boom")])).get_quote("AAPL")


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["", "<!DOCTYPE html><html>x</html>", "x" * 65])
async def test_implausible_crumb_is_provider_error(bad: str) -> None:
    fake = FakeYahoo([_ok()], crumbs=[bad])
    with pytest.raises(ProviderError):
        await _provider(fake).get_quote("AAPL")
    assert fake.summary_requests == []


@pytest.mark.asyncio
async def test_transport_failure_is_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(ProviderError):
        await _provider(handler).get_quote("AAPL")


@pytest.mark.asyncio
@pytest.mark.parametrize("symbol", ["", "AA PL", "A/B", "../x", "A" * 21, "AAPL?x=1"])
async def test_invalid_symbol_rejected_before_any_request(symbol: str) -> None:
    fake = FakeYahoo([_ok()])
    with pytest.raises(ProviderError):
        await _provider(fake).get_analyst_data(symbol)
    assert fake.requests == []


@pytest.mark.asyncio
async def test_exchange_suffix_symbols_are_accepted() -> None:
    fake = FakeYahoo([_ok()])
    await _provider(fake).get_quote("sap.de")
    assert fake.summary_requests[0].url.path.endswith("/SAP.DE")
