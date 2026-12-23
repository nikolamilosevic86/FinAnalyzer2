"""Yahoo news provider tests — recorded-shape fixtures, no live calls."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.ingestion.base import NoDataError, ProviderError, RateLimitError
from app.ingestion.yahoo_news import YahooNewsProvider
from app.sync.news import title_hash

_FIXTURES = Path(__file__).parent / "fixtures" / "yahoo"
_BASE_URL = "https://query1.finance.yahoo.com"
_RSS_HOST = "feeds.finance.yahoo.com"
_SEARCH_PATH = "/v1/finance/search"

Handler = Callable[[httpx.Request], httpx.Response]


def _json(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((_FIXTURES / name).read_text())
    return data


def _xml(name: str) -> bytes:
    return (_FIXTURES / name).read_bytes()


def _provider(handler: Handler) -> YahooNewsProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=_BASE_URL)
    return YahooNewsProvider(client=client)


def _router(
    search: httpx.Response,
    rss: httpx.Response | None = None,
    calls: list[httpx.Request] | None = None,
) -> Handler:
    """Route search vs RSS requests to canned responses."""

    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if request.url.host == _RSS_HOST:
            if rss is None:
                raise AssertionError("RSS feed must not be called")
            return rss
        assert request.url.path == _SEARCH_PATH
        return search

    return handler


def _rss_response(name: str) -> httpx.Response:
    return httpx.Response(200, content=_xml(name), headers={"Content-Type": "application/rss+xml"})


async def test_search_items_map_to_sync_shape() -> None:
    """Search stories map to the news-sync dict shape with provenance."""
    calls: list[httpx.Request] = []
    provider = _provider(
        _router(httpx.Response(200, json=_json("news_search_aapl.json")), calls=calls)
    )

    news = await provider.get_news("AAPL")

    first = news[0]
    assert set(first) == {
        "news_id",
        "ticker",
        "published_at",
        "title",
        "summary",
        "url",
        "publisher",
        "source",
        "hash",
    }
    assert first["news_id"] == "yahoo-3f1c2a9e-1111-4c1b-9a8e-0b2d6f7a1c01"
    assert first["ticker"] == "AAPL"
    assert first["title"] == "Apple beats quarterly estimates & raises dividend"
    assert first["publisher"] == "Reuters"
    assert first["source"] == "yahoo_news"
    assert first["url"] == "https://finance.yahoo.com/news/apple-beats-estimates-120000123.html"
    assert first["hash"] == title_hash(first["title"])
    published = datetime.fromisoformat(first["published_at"])
    assert published.tzinfo is not None
    assert published.timestamp() == 1766400000
    request = calls[0]
    assert request.url.params["q"] == "AAPL"
    assert request.url.params["quotesCount"] == "0"
    assert request.headers["User-Agent"] == "Mozilla/5.0"


async def test_search_drops_stories_whose_related_tickers_exclude_ticker() -> None:
    """Unrelated stories (relatedTickers present without the ticker) are dropped."""
    provider = _provider(_router(httpx.Response(200, json=_json("news_search_aapl.json"))))

    news = await provider.get_news("AAPL")

    titles = [item["title"] for item in news]
    assert "Oil prices slip as supply worries ease" not in titles
    # A story without relatedTickers is kept (no evidence it is unrelated).
    assert "Apple supplier ramps iPhone production" in titles
    assert len(news) == 2


async def test_empty_search_falls_back_to_rss() -> None:
    """When search returns no news, the RSS headline feed is parsed."""
    calls: list[httpx.Request] = []
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=_rss_response("news_rss_aapl.xml"),
            calls=calls,
        )
    )

    news = await provider.get_news("AAPL")

    assert [item["title"] for item in news] == [
        "Apple unveils new Vision headset",
        "Apple shares climb in early trading",
    ]
    first = news[0]
    assert first["news_id"] == "yahoo-7d6c5b4a-4444-4c1b-9a8e-0b2d6f7a1c04"
    assert first["source"] == "yahoo_news"
    assert datetime.fromisoformat(first["published_at"]).isoformat() == (
        "2026-12-22T14:00:00+00:00"
    )
    rss_request = calls[-1]
    assert rss_request.url.host == _RSS_HOST
    assert rss_request.url.params["s"] == "AAPL"


async def test_rss_permalink_guid_uses_link_digest_id() -> None:
    """A permalink GUID (a URL, not an id) falls back to sha256(link)[:24]."""
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=_rss_response("news_rss_aapl.xml"),
        )
    )

    news = await provider.get_news("AAPL")

    second = news[1]
    digest = hashlib.sha256(second["url"].encode("utf-8")).hexdigest()[:24]
    assert second["news_id"] == f"yahoo-{digest}"


async def test_rss_summary_html_is_stripped() -> None:
    """HTML tags (and script bodies) are stripped from RSS descriptions."""
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=_rss_response("news_rss_aapl.xml"),
        )
    )

    news = await provider.get_news("AAPL")

    assert news[0]["summary"] == "Apple on Monday unveiled a headset."


async def test_rss_non_http_url_item_is_dropped() -> None:
    """Items whose link is not http/https (e.g. ``javascript:``) are dropped."""
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=_rss_response("news_rss_aapl.xml"),
        )
    )

    news = await provider.get_news("AAPL")

    assert all(item["url"].startswith(("http://", "https://")) for item in news)
    assert "Suspicious script link" not in [item["title"] for item in news]


async def test_search_non_http_url_item_is_dropped() -> None:
    """Search stories with a non-http(s) link are dropped."""
    payload = _json("news_search_aapl.json")
    payload["news"][0]["link"] = "ftp://evil.example/file"
    provider = _provider(_router(httpx.Response(200, json=payload)))

    news = await provider.get_news("AAPL")

    assert all(item["url"].startswith("https://") for item in news)
    assert len(news) == 1


async def test_rss_with_doctype_is_rejected() -> None:
    """A feed declaring a DOCTYPE/ENTITY is rejected before parsing (XXE defense)."""
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=_rss_response("news_rss_doctype.xml"),
        )
    )

    with pytest.raises(ProviderError, match="DOCTYPE"):
        await provider.get_news("AAPL")


async def test_malformed_rss_raises_provider_error() -> None:
    """Unparseable XML maps to ProviderError."""
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=httpx.Response(200, content=b"<rss><channel><item>"),
        )
    )

    with pytest.raises(ProviderError, match="XML"):
        await provider.get_news("AAPL")


async def test_search_429_raises_rate_limit_error() -> None:
    """HTTP 429 maps to RateLimitError."""
    provider = _provider(_router(httpx.Response(429, text="Too Many Requests")))

    with pytest.raises(RateLimitError):
        await provider.get_news("AAPL")


async def test_rss_429_raises_rate_limit_error() -> None:
    """HTTP 429 from the RSS fallback maps to RateLimitError."""
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=httpx.Response(429, text="Too Many Requests"),
        )
    )

    with pytest.raises(RateLimitError):
        await provider.get_news("AAPL")


async def test_search_server_error_raises_provider_error() -> None:
    """A non-200, non-429 status maps to ProviderError."""
    provider = _provider(_router(httpx.Response(503, text="unavailable")))

    with pytest.raises(ProviderError, match="HTTP 503"):
        await provider.get_news("AAPL")


async def test_search_bad_json_raises_provider_error() -> None:
    """A 200 with a non-JSON body maps to ProviderError."""
    provider = _provider(_router(httpx.Response(200, text="<html>oops</html>")))

    with pytest.raises(ProviderError, match="JSON"):
        await provider.get_news("AAPL")


async def test_search_schema_violation_raises_provider_error() -> None:
    """A JSON body whose ``news`` is not a list maps to ProviderError."""
    provider = _provider(_router(httpx.Response(200, json={"news": "nope"})))

    with pytest.raises(ProviderError, match="schema"):
        await provider.get_news("AAPL")


async def test_transport_error_raises_provider_error() -> None:
    """Transport failures map to ProviderError."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    provider = _provider(handler)

    with pytest.raises(ProviderError, match="ConnectError"):
        await provider.get_news("AAPL")


async def test_no_items_from_either_source_raises_no_data() -> None:
    """Empty search plus empty RSS feed raises NoDataError."""
    provider = _provider(
        _router(
            httpx.Response(200, json=_json("news_search_empty.json")),
            rss=_rss_response("news_rss_empty.xml"),
        )
    )

    with pytest.raises(NoDataError):
        await provider.get_news("ZZZZ")


async def test_invalid_symbol_rejected_before_request() -> None:
    """A symbol outside the allowlist is rejected without any HTTP call."""
    calls: list[httpx.Request] = []
    provider = _provider(_router(httpx.Response(200, json={}), calls=calls))

    with pytest.raises(ProviderError, match="invalid symbol"):
        await provider.get_news("AAPL&q=evil")
    assert calls == []


async def test_overlong_title_and_summary_are_bounded() -> None:
    """Titles and summaries are truncated to bounded lengths."""
    payload = _json("news_search_aapl.json")
    payload["news"] = [payload["news"][0]]
    payload["news"][0]["title"] = "A" * 5000
    provider = _provider(_router(httpx.Response(200, json=payload)))

    news = await provider.get_news("AAPL")

    assert 0 < len(news[0]["title"]) <= 500


async def test_items_missing_title_are_skipped() -> None:
    """Stories without a usable title are skipped (not stored as blanks)."""
    payload = _json("news_search_aapl.json")
    payload["news"][0]["title"] = "   <b></b> "
    provider = _provider(_router(httpx.Response(200, json=payload)))

    news = await provider.get_news("AAPL")

    assert len(news) == 1
    assert news[0]["title"] == "Apple supplier ramps iPhone production"
