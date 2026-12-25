"""Finnhub provider tests (P0.7) — fixture-based, no live calls."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.ingestion.base import NoDataError, ProviderError, RateLimitError
from app.ingestion.finnhub import FinnhubProvider

sys.path.insert(0, str(Path(__file__).parent / "fixtures" / "finnhub"))
from responses import (  # noqa: E402
    FINNHUB_EARNINGS_CALENDAR,
    FINNHUB_INSIDER,
    FINNHUB_NEWS,
    FINNHUB_PEERS,
    FINNHUB_RECOMMENDATIONS,
)


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://finnhub.io")


def _provider(handler: Any, token: str = "test" + "-token") -> FinnhubProvider:
    return FinnhubProvider(client=_client(handler), api_key=token)


async def test_news_parses_fields() -> None:
    """Company news maps to the news-item shape with schema validation."""

    def handler(request: httpx.Request) -> httpx.Response:
        # The token travels in a header so it never lands in request-URL logs.
        assert request.headers["x-finnhub-token"] == "test-token"
        assert "token" not in request.url.params
        return httpx.Response(200, json=FINNHUB_NEWS)

    provider = _provider(handler)
    news = await provider.get_news("NVDA")

    assert len(news) == 1
    item = news[0]
    assert item["title"] == "Nvidia beats Q3 estimates"
    assert item["publisher"] == "CNBC"
    assert item["url"].startswith("https://")
    assert item["published_at"] is not None


async def test_news_schema_validation_rejects_malformed() -> None:
    """A news item missing required fields raises ProviderError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"headline": "no url or id"}])

    provider = _provider(handler)
    with pytest.raises(ProviderError, match="schema"):
        await provider.get_news("NVDA")


async def test_recommendations_parse() -> None:
    """Rating distribution maps to the analyst-data shape."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FINNHUB_RECOMMENDATIONS)

    provider = _provider(handler)
    data = await provider.get_analyst_data("NVDA")

    assert data["distribution"] == {
        "strong_buy": 13,
        "buy": 24,
        "hold": 7,
        "sell": 0,
        "strong_sell": 0,
    }
    assert data["source"] == "finnhub"


async def test_insider_transactions_parse() -> None:
    """Insider transactions map buy/sell codes to tx types."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FINNHUB_INSIDER)

    provider = _provider(handler)
    txs = await provider.get_insider_tx("NVDA")

    assert len(txs) == 1
    assert txs[0]["tx_type"] == "sell"  # code S
    assert txs[0]["person"] == "Jensen Huang"


async def test_earnings_calendar_parses() -> None:
    """Earnings calendar maps to the calendar shape."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FINNHUB_EARNINGS_CALENDAR)

    provider = _provider(handler)
    entry = await provider.get_calendar("NVDA")

    assert entry["earnings_date"] == "2027-02-25"
    assert entry["eps_estimate"] == 1.35
    assert entry["hour"] == "amc"


async def test_peers_parse() -> None:
    """Peers return a ticker list."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FINNHUB_PEERS)

    provider = _provider(handler)
    peers = await provider.get_peers("NVDA")
    assert peers == ["AMD", "INTC", "QCOM", "AVGO"]


async def test_429_raises_rate_limit_error() -> None:
    """HTTP 429 maps to RateLimitError for backoff handling."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="rate limited")

    provider = _provider(handler)
    with pytest.raises(RateLimitError):
        await provider.get_news("NVDA")


async def test_empty_news_raises_no_data() -> None:
    """An empty news list is NoDataError (error-as-data defense, §5.3)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    provider = _provider(handler)
    with pytest.raises(NoDataError):
        await provider.get_news("NVDA")


async def test_requires_token() -> None:
    """Constructing without a token raises — no accidental anonymous calls."""
    with pytest.raises(ValueError, match="token"):
        FinnhubProvider(api_key="")


async def test_news_window_uses_the_from_parameter_finnhub_expects() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json=FINNHUB_NEWS)

    await _provider(handler).get_news("NVDA")

    assert "from" in seen and "_from" not in seen


async def test_transport_errors_are_provider_errors_so_the_chain_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out")

    with pytest.raises(ProviderError):
        await _provider(handler).get_news("NVDA")


@pytest.mark.parametrize(
    ("method", "body"),
    [
        ("get_analyst_data", {"error": "unexpected"}),
        ("get_news", {"error": "unexpected"}),
        ("get_news", [{"id": 1, "headline": "h", "url": "https://x"}]),
        ("get_insider_tx", ["not", "a", "dict"]),
        ("get_calendar", ["not", "a", "dict"]),
        ("get_peers", {"error": "unexpected"}),
    ],
)
async def test_malformed_payloads_are_provider_errors(method: str, body: Any) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    with pytest.raises(ProviderError):
        await getattr(_provider(handler), method)("NVDA")


async def test_invalid_json_is_a_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>")

    with pytest.raises(ProviderError):
        await _provider(handler).get_peers("NVDA")
