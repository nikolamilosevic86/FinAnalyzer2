"""Yahoo Finance news provider: company headlines without an API key (design §5.1).

Fallback news source for machines without a Finnhub token (and because
yfinance's ``get_news`` uses endpoints that are frequently blocked). Two
public, cookie/crumb-free endpoints are used with a browser ``User-Agent``:

1. **Search** (primary) — ``query1.finance.yahoo.com/v1/finance/search``
   returns JSON stories with ``relatedTickers``. Search is fuzzy and can
   return unrelated stories, so when ``relatedTickers`` is present it must
   contain the requested ticker.
2. **RSS headline feed** (fallback when search has no news) —
   ``feeds.finance.yahoo.com/rss/2.0/headline`` (RSS 2.0 XML).

All provider data is untrusted (design §5.3 "error-as-data"): the schema is
validated, HTML is stripped from titles/summaries, lengths are bounded, only
``http``/``https`` links are accepted, and XML declaring a DOCTYPE/ENTITY is
rejected before parsing.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET  # noqa: N817 - conventional alias
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.ingestion.base import DataProvider, NoDataError, ProviderError, RateLimitError
from app.ingestion.ratelimit import RateLimiter
from app.sync.news import title_hash

_BASE_URL = "https://query1.finance.yahoo.com"
_SEARCH_PATH = "/v1/finance/search"
# Absolute URL: a fixed host from code, never derived from user input (SSRF).
_RSS_URL = "https://feeds.finance.yahoo.com/rss/2.0/headline"
_RSS_REGION = "US"
_RSS_LANG = "en-US"
# A plain browser UA is all these endpoints require (no cookie/crumb).
_USER_AGENT = "Mozilla/5.0"
_TIMEOUT_SECONDS = 20.0
# Conservative sustained rate for unofficial endpoints (design §5.1.1).
_CALLS_PER_SECOND = 3.0
_NEWS_COUNT = 20
_HTTP_OK = 200
_HTTP_TOO_MANY_REQUESTS = 429
_SOURCE = "yahoo_news"
_NEWS_ID_PREFIX = "yahoo-"
_LINK_DIGEST_CHARS = 24

# Bounds on untrusted fields (DB: publisher String(255), news_id String(64)).
_MAX_TITLE_CHARS = 500
_MAX_SUMMARY_CHARS = 2000
_MAX_PUBLISHER_CHARS = 255
_MAX_URL_CHARS = 2048
_MAX_RSS_BYTES = 2_000_000
_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})

# Tickers (incl. exchange suffixes like ``SAP.DE``, indices like ``^GSPC``).
_SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9.\-^=]{1,20}$")
# Opaque story ids (Yahoo uuids); bounded so news_id fits String(64).
_STORY_ID_PATTERN = re.compile(r"^[A-Za-z0-9\-]{1,57}$")
_WHITESPACE = re.compile(r"\s+")
# Markers of DTD processing (XXE / billion-laughs). The stdlib parser is not
# hardened against entity expansion and ``defusedxml`` is not a dependency,
# so any document declaring a DOCTYPE or ENTITY is refused before parsing.
_FORBIDDEN_XML_MARKERS = (b"<!doctype", b"<!entity")
_SKIPPED_HTML_TAGS = frozenset({"script", "style"})


class _TextExtractor(HTMLParser):
    """Collects text content, dropping tags and script/style bodies."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED_HTML_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_HTML_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def _clean_text(value: Any, max_chars: int) -> str | None:
    """Strip HTML, unescape entities, collapse whitespace, and bound length.

    Args:
        value: Untrusted provider value (non-strings yield ``None``).
        max_chars: Maximum length of the returned text.

    Returns:
        Plain text, or ``None`` when nothing readable remains.
    """
    if not isinstance(value, str):
        return None
    extractor = _TextExtractor()
    extractor.feed(value)
    extractor.close()
    text = _WHITESPACE.sub(" ", extractor.text()).strip()
    return text[:max_chars] if text else None


def _clean_url(value: Any) -> str | None:
    """Return ``value`` if it is a bounded absolute http(s) URL, else ``None``."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or len(url) > _MAX_URL_CHARS:
        return None
    parts = urlsplit(url)
    if parts.scheme.lower() not in _ALLOWED_URL_SCHEMES or not parts.netloc:
        return None
    return url


def _news_id(story_id: Any, url: str) -> str:
    """``yahoo-<story id>`` when the id is well-formed, else a link digest."""
    if isinstance(story_id, str) and _STORY_ID_PATTERN.fullmatch(story_id.strip()):
        return f"{_NEWS_ID_PREFIX}{story_id.strip()}"
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:_LINK_DIGEST_CHARS]
    return f"{_NEWS_ID_PREFIX}{digest}"


def _from_unix(value: Any) -> datetime | None:
    """Aware UTC datetime from a positive unix timestamp, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _from_rfc822(value: str | None) -> datetime | None:
    """Aware datetime from an RSS ``pubDate`` (naive values assumed UTC)."""
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


class YahooNewsProvider(DataProvider):
    """Yahoo search + RSS headline source for company news (no API key)."""

    name = _SOURCE

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        """Create the provider.

        Args:
            client: Optional pre-configured HTTP client (tests inject one with
                ``httpx.MockTransport``). The default client honours the
                standard proxy/CA environment settings (``trust_env``) and
                keeps TLS verification on.
        """
        self._client = client or httpx.AsyncClient(base_url=_BASE_URL, timeout=_TIMEOUT_SECONDS)
        self._limiter = RateLimiter(rate_per_second=_CALLS_PER_SECOND)

    async def get_news(self, ticker: str) -> list[dict[str, Any]]:
        """Return recent news items for ``ticker`` in the news-sync shape.

        Queries the search endpoint first and falls back to the RSS headline
        feed when search yields no usable stories.

        Args:
            ticker: Yahoo symbol (``AAPL``, ``SAP.DE``).

        Returns:
            Dicts with ``news_id``, ``ticker``, ``published_at`` (ISO, aware),
            ``title``, ``summary``, ``url``, ``publisher``, ``source``,
            ``hash`` (sha256 of the normalized title).

        Raises:
            RateLimitError: HTTP 429 from either endpoint.
            NoDataError: Neither endpoint returned a usable story.
            ProviderError: Invalid symbol, transport failure, other non-200
                status, malformed JSON/XML, or a DOCTYPE/ENTITY declaration.
        """
        if not _SYMBOL_PATTERN.fullmatch(ticker):
            raise ProviderError(f"{self.name}: invalid symbol {ticker!r}")
        symbol = ticker.upper()
        items = await self._search_news(symbol)
        if not items:
            items = await self._rss_news(symbol)
        if not items:
            raise NoDataError(f"{self.name}: no news for {symbol}")
        return items

    async def _get(self, url: str, params: dict[str, str], symbol: str) -> httpx.Response:
        """Rate-limited GET with transport/status error mapping."""
        await self._limiter.acquire()
        try:
            response = await self._client.get(
                url, params=params, headers={"User-Agent": _USER_AGENT}
            )
        except httpx.HTTPError as exc:
            message = f"{self.name}: {type(exc).__name__} fetching {symbol}"
            raise ProviderError(message) from exc
        if response.status_code == _HTTP_TOO_MANY_REQUESTS:
            raise RateLimitError(f"{self.name}: rate limited (HTTP 429) for {symbol}")
        if response.status_code != _HTTP_OK:
            raise ProviderError(f"{self.name}: HTTP {response.status_code} for {symbol}")
        return response

    async def _search_news(self, symbol: str) -> list[dict[str, Any]]:
        """Fetch and map search-endpoint stories related to ``symbol``."""
        response = await self._get(
            _SEARCH_PATH,
            {"q": symbol, "newsCount": str(_NEWS_COUNT), "quotesCount": "0"},
            symbol,
        )
        try:
            body = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProviderError(f"{self.name}: invalid JSON for {symbol}") from exc
        stories = body.get("news", []) if isinstance(body, dict) else None
        if not isinstance(stories, list):
            raise ProviderError(f"{self.name}: search schema violation for {symbol}")

        items: list[dict[str, Any]] = []
        for story in stories:
            if not isinstance(story, dict):
                continue
            related = story.get("relatedTickers")
            if isinstance(related, list) and symbol not in {
                str(entry).upper() for entry in related
            }:
                continue
            item = self._build_item(
                symbol,
                story_id=story.get("uuid"),
                title=story.get("title"),
                summary=None,
                url=story.get("link"),
                publisher=story.get("publisher"),
                published=_from_unix(story.get("providerPublishTime")),
            )
            if item is not None:
                items.append(item)
        return items

    async def _rss_news(self, symbol: str) -> list[dict[str, Any]]:
        """Fetch and map the RSS headline feed for ``symbol``."""
        response = await self._get(
            _RSS_URL,
            {"s": symbol, "region": _RSS_REGION, "lang": _RSS_LANG},
            symbol,
        )
        root = self._parse_xml(response.content, symbol)
        items: list[dict[str, Any]] = []
        for node in root.iter("item"):
            guid = node.find("guid")
            is_permalink = guid is not None and guid.get("isPermaLink", "true").lower() == "true"
            item = self._build_item(
                symbol,
                story_id=None if guid is None or is_permalink else guid.text,
                title=node.findtext("title"),
                summary=node.findtext("description"),
                url=node.findtext("link"),
                publisher=None,
                published=_from_rfc822(node.findtext("pubDate")),
            )
            if item is not None:
                items.append(item)
        return items

    def _parse_xml(self, content: bytes, symbol: str) -> ET.Element:
        """Parse an RSS document after size and DTD (XXE) guards.

        Raises:
            ProviderError: Oversized body, DOCTYPE/ENTITY present, or
                malformed XML.
        """
        if len(content) > _MAX_RSS_BYTES:
            raise ProviderError(f"{self.name}: RSS body too large for {symbol}")
        lowered = content.lower()
        if any(marker in lowered for marker in _FORBIDDEN_XML_MARKERS):
            raise ProviderError(f"{self.name}: RSS DOCTYPE/ENTITY rejected for {symbol}")
        try:
            return ET.fromstring(content)  # noqa: S314 - DTDs rejected above
        except ET.ParseError as exc:
            raise ProviderError(f"{self.name}: invalid XML for {symbol}") from exc

    def _build_item(
        self,
        symbol: str,
        *,
        story_id: Any,
        title: Any,
        summary: Any,
        url: Any,
        publisher: Any,
        published: datetime | None,
    ) -> dict[str, Any] | None:
        """Validate one story into the sync shape; ``None`` drops it."""
        clean_title = _clean_text(title, _MAX_TITLE_CHARS)
        clean_url = _clean_url(url)
        if clean_title is None or clean_url is None or published is None:
            return None
        return {
            "news_id": _news_id(story_id, clean_url),
            "ticker": symbol,
            "published_at": published.isoformat(),
            "title": clean_title,
            "summary": _clean_text(summary, _MAX_SUMMARY_CHARS),
            "url": clean_url,
            "publisher": _clean_text(publisher, _MAX_PUBLISHER_CHARS),
            "source": _SOURCE,
            "hash": title_hash(clean_title),
        }
