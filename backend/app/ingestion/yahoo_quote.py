"""Yahoo quoteSummary provider: analyst consensus and quote-level valuation fields.

Finnhub needs an API key and yfinance's ``.info`` is routinely rate-limited
(HTTP 429), which leaves the Analysts pillar N/A. Yahoo's
``/v10/finance/quoteSummary`` endpoint still works when called with a session
cookie plus a *crumb*:

1. ``GET https://fc.yahoo.com`` (a 404 that nevertheless sets the ``A3`` cookie;
   the cookie is kept by the :class:`httpx.AsyncClient` cookie jar),
2. ``GET /v1/test/getcrumb`` with the same client returns the crumb string,
3. ``GET /v10/finance/quoteSummary/{symbol}?modules=...&crumb=...``.

An expired crumb (HTTP 401/403 or ``Unauthorized``/``Invalid Crumb`` body) is
refreshed exactly once per failure — concurrent callers share a single
refresh — and the request retried once.

The payload is untrusted ("error-as-data" defense, design §5.3): only finite
numbers are used and anything missing is omitted, never defaulted. One
quoteSummary request per symbol serves both :meth:`get_analyst_data` and
:meth:`get_quote` through a short per-instance cache.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections.abc import Callable
from typing import Any, TypeGuard

import httpx

from app.ingestion.base import DataProvider, NoDataError, ProviderError, RateLimitError
from app.ingestion.ratelimit import RateLimiter

_BASE_URL = "https://query1.finance.yahoo.com"
_COOKIE_URL = "https://fc.yahoo.com"
_CRUMB_PATH = "/v1/test/getcrumb"
_SUMMARY_PATH = "/v10/finance/quoteSummary/{symbol}"
_MODULES = "recommendationTrend,financialData,defaultKeyStatistics,summaryDetail"
_USER_AGENT = "Mozilla/5.0"
_TIMEOUT_SECONDS = 20.0
_CALLS_PER_SECOND = 5.0
_CACHE_TTL_SECONDS = 60.0
_CACHE_MAX_ENTRIES = 512
_MAX_CRUMB_LENGTH = 64
_HTTP_OK = 200
_HTTP_UNAUTHORIZED = 401
_HTTP_FORBIDDEN = 403
_HTTP_NOT_FOUND = 404
_HTTP_TOO_MANY_REQUESTS = 429
_ERROR_NOT_FOUND = "Not Found"
_ERROR_UNAUTHORIZED = "Unauthorized"
_SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9.\-^=]{1,20}$")
_CRUMB_PATTERN = re.compile(r"^[A-Za-z0-9._\-/]+$")
_CURRENT_PERIOD = "0m"
# (output key, Yahoo bucket key) for the five rating buckets.
_BUCKETS: tuple[tuple[str, str], ...] = (
    ("strong_buy", "strongBuy"),
    ("buy", "buy"),
    ("hold", "hold"),
    ("sell", "sell"),
    ("strong_sell", "strongSell"),
)
# (output key, module, Yahoo field) in priority order; first finite value wins.
_QUOTE_FIELDS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("market_cap", (("summaryDetail", "marketCap"),)),
    ("shares_outstanding", (("defaultKeyStatistics", "sharesOutstanding"),)),
    (
        "forward_pe",
        (("summaryDetail", "forwardPE"), ("defaultKeyStatistics", "forwardPE")),
    ),
    ("trailing_pe", (("summaryDetail", "trailingPE"),)),
    ("beta", (("summaryDetail", "beta"), ("defaultKeyStatistics", "beta"))),
    ("book_value", (("defaultKeyStatistics", "bookValue"),)),
    ("price_to_book", (("defaultKeyStatistics", "priceToBook"),)),
    ("trailing_eps", (("defaultKeyStatistics", "trailingEps"),)),
    ("forward_eps", (("defaultKeyStatistics", "forwardEps"),)),
    ("dividend_yield", (("summaryDetail", "dividendYield"),)),
    ("target_mean_price", (("financialData", "targetMeanPrice"),)),
    ("recommendation_mean", (("financialData", "recommendationMean"),)),
)


class _CrumbRejectedError(Exception):
    """Internal signal: Yahoo rejected the crumb/cookie (refresh and retry once)."""


def _is_number(value: Any) -> TypeGuard[int | float]:
    """True for real numbers (ints/floats, not bools)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _finite(value: Any) -> float | None:
    """Return ``value`` as a float if it is a finite number (or ``{"raw": n}``), else ``None``."""
    if isinstance(value, dict):
        value = value.get("raw")
    if _is_number(value) and math.isfinite(value):
        return float(value)
    return None


def _count(value: Any) -> int | None:
    """Return a finite, non-negative whole-number count, else ``None``."""
    number = _finite(value)
    if number is None or number < 0 or number != int(number):
        return None
    return int(number)


class YahooQuoteProvider(DataProvider):
    """Yahoo quoteSummary source for analyst consensus and quote-level fundamentals."""

    name = "yahoo_quote"

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        calls_per_second: float = _CALLS_PER_SECOND,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Create the provider.

        Args:
            client: Optional pre-configured HTTP client (tests inject one with
                ``httpx.MockTransport``). Its cookie jar must persist across
                requests — the crumb is bound to the cookie. The default
                client honours the standard proxy/CA environment settings and
                keeps TLS verification on.
            calls_per_second: Maximum sustained request rate (all calls,
                including the cookie/crumb handshake).
            clock: Monotonic time source in seconds (injectable for cache tests).
        """
        self._client = client or httpx.AsyncClient(base_url=_BASE_URL, timeout=_TIMEOUT_SECONDS)
        self._limiter = RateLimiter(rate_per_second=calls_per_second)
        self._clock = clock
        self._crumb: str | None = None
        self._crumb_lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    async def _get(self, url: str, *, params: dict[str, str] | None = None) -> httpx.Response:
        """Rate-limited GET with the browser User-Agent.

        Raises:
            ProviderError: Transport failure.
        """
        await self._limiter.acquire()
        try:
            return await self._client.get(url, params=params, headers={"User-Agent": _USER_AGENT})
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.name}: {type(exc).__name__} fetching {url}") from exc

    async def _fetch_crumb(self) -> str:
        """Run the cookie + crumb handshake and return a validated crumb.

        Raises:
            RateLimitError: HTTP 429 on the crumb endpoint.
            ProviderError: Transport failure, non-200 status, or a body that is
                not a plausible crumb (empty, HTML, too long).
        """
        # The 404 is expected: only the Set-Cookie header matters.
        cookie_response = await self._get(_COOKIE_URL)
        if cookie_response.status_code == _HTTP_TOO_MANY_REQUESTS:
            raise RateLimitError(f"{self.name}: rate limited (HTTP 429) on cookie request")
        response = await self._get(_CRUMB_PATH)
        if response.status_code == _HTTP_TOO_MANY_REQUESTS:
            raise RateLimitError(f"{self.name}: rate limited (HTTP 429) on crumb request")
        if response.status_code != _HTTP_OK:
            raise ProviderError(f"{self.name}: crumb request HTTP {response.status_code}")
        crumb = response.text.strip()
        if not crumb or len(crumb) > _MAX_CRUMB_LENGTH or not _CRUMB_PATTERN.fullmatch(crumb):
            raise ProviderError(f"{self.name}: invalid crumb response")
        return crumb

    async def _get_crumb(self, stale: str | None = None) -> str:
        """Return the shared crumb, fetching it if absent or if ``stale`` was rejected.

        Args:
            stale: The crumb that was just rejected. If another caller has
                already replaced it, the fresh crumb is reused (no second
                handshake).
        """
        async with self._crumb_lock:
            if self._crumb is None or self._crumb == stale:
                self._crumb = None
                self._crumb = await self._fetch_crumb()
            return self._crumb

    async def _request_summary(self, symbol: str, crumb: str) -> dict[str, Any]:
        """GET quoteSummary once and return ``result[0]``.

        Raises:
            _CrumbRejectedError: HTTP 401/403 or an ``Unauthorized`` error body.
            RateLimitError: HTTP 429.
            NoDataError: Unknown symbol or empty result.
            ProviderError: Other non-200 status or malformed body.
        """
        response = await self._get(
            _SUMMARY_PATH.format(symbol=symbol),
            params={"modules": _MODULES, "crumb": crumb},
        )
        status = response.status_code
        if status == _HTTP_TOO_MANY_REQUESTS:
            raise RateLimitError(f"{self.name}: rate limited (HTTP 429) for {symbol}")
        if status in (_HTTP_UNAUTHORIZED, _HTTP_FORBIDDEN):
            raise _CrumbRejectedError
        try:
            body = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            if status == _HTTP_NOT_FOUND:
                raise NoDataError(f"{self.name}: no quote data for {symbol}") from exc
            if status != _HTTP_OK:
                raise ProviderError(f"{self.name}: HTTP {status} for {symbol}") from exc
            raise ProviderError(f"{self.name}: invalid JSON for {symbol}") from exc
        if not isinstance(body, dict):
            raise ProviderError(f"{self.name}: schema violation for {symbol}")

        envelope = body.get("quoteSummary") or body.get("finance")
        if not isinstance(envelope, dict):
            raise ProviderError(f"{self.name}: schema violation for {symbol}")
        error = envelope.get("error")
        if error:
            code = error.get("code") if isinstance(error, dict) else None
            if code == _ERROR_UNAUTHORIZED:
                raise _CrumbRejectedError
            if code == _ERROR_NOT_FOUND:
                raise NoDataError(f"{self.name}: no quote data for {symbol}")
            raise ProviderError(f"{self.name}: upstream error for {symbol}")
        if status == _HTTP_NOT_FOUND:
            raise NoDataError(f"{self.name}: no quote data for {symbol}")
        if status != _HTTP_OK:
            raise ProviderError(f"{self.name}: HTTP {status} for {symbol}")
        results = envelope.get("result")
        if not results:
            raise NoDataError(f"{self.name}: empty quote result for {symbol}")
        if not isinstance(results, list) or not isinstance(results[0], dict):
            raise ProviderError(f"{self.name}: schema violation for {symbol}")
        result: dict[str, Any] = results[0]
        return result

    async def _fetch_summary(self, ticker: str) -> dict[str, Any]:
        """Return the (cached) quoteSummary ``result[0]`` for ``ticker``.

        Raises:
            RateLimitError: Yahoo returned HTTP 429.
            NoDataError: Unknown symbol.
            ProviderError: Invalid symbol, transport failure, a crumb rejected
                even after one refresh, or a malformed payload.
        """
        symbol = ticker.upper()
        if not _SYMBOL_PATTERN.fullmatch(symbol):
            raise ProviderError(f"{self.name}: invalid symbol {ticker!r}")
        now = self._clock()
        cached = self._cache.get(symbol)
        if cached is not None and cached[0] > now:
            return cached[1]

        crumb = await self._get_crumb()
        try:
            result = await self._request_summary(symbol, crumb)
        except _CrumbRejectedError:
            crumb = await self._get_crumb(stale=crumb)
            try:
                result = await self._request_summary(symbol, crumb)
            except _CrumbRejectedError as exc:
                raise ProviderError(f"{self.name}: crumb rejected for {symbol}") from exc

        if len(self._cache) >= _CACHE_MAX_ENTRIES:
            self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            if len(self._cache) >= _CACHE_MAX_ENTRIES:
                self._cache.clear()
        self._cache[symbol] = (now + _CACHE_TTL_SECONDS, result)
        return result

    @staticmethod
    def _module(result: dict[str, Any], module: str) -> dict[str, Any]:
        """Return ``result[module]`` if it is an object, else an empty dict."""
        value = result.get(module)
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _bucket(entry: Any) -> dict[str, int] | None:
        """Parse one ``recommendationTrend`` entry into the five rating counts.

        Returns ``None`` if any count is missing/invalid or all counts are zero
        (no coverage) — never a partially trusted bucket.
        """
        if not isinstance(entry, dict):
            return None
        counts = {key: _count(entry.get(yahoo_key)) for key, yahoo_key in _BUCKETS}
        if any(value is None for value in counts.values()):
            return None
        parsed = {key: value for key, value in counts.items() if value is not None}
        return parsed if sum(parsed.values()) > 0 else None

    async def get_analyst_data(self, ticker: str) -> dict[str, Any]:
        """Return the analyst rating distribution and price target for ``ticker``.

        Args:
            ticker: Yahoo symbol, including any exchange suffix (``SAP.DE``).

        Returns:
            ``{"ticker", "distribution"`` (current-month counts of
            ``strong_buy``/``buy``/``hold``/``sell``/``strong_sell``; empty if
            Yahoo reports none), ``"period": "0m"``, ``"mean_target"``
            (mean analyst price target in the listing currency, or ``None``),
            ``"analyst_count"`` (number of opinions, or ``None``),
            ``"history"`` (older monthly buckets, newest first, each with a
            ``period``), ``"source": "yahoo_quote"}``.

        Raises:
            RateLimitError: Yahoo returned HTTP 429.
            NoDataError: Unknown symbol, or neither a rating distribution nor a
                price target/opinion count is available.
            ProviderError: Invalid symbol, transport failure, or malformed payload.
        """
        symbol = ticker.upper()
        result = await self._fetch_summary(symbol)
        trend = self._module(result, "recommendationTrend").get("trend")
        distribution: dict[str, int] = {}
        history: list[dict[str, Any]] = []
        for entry in trend if isinstance(trend, list) else []:
            bucket = self._bucket(entry)
            period = entry.get("period") if isinstance(entry, dict) else None
            if bucket is None or not isinstance(period, str):
                continue
            if period == _CURRENT_PERIOD:
                distribution = bucket
            else:
                history.append({"period": period, **bucket})

        financial = self._module(result, "financialData")
        mean_target = _finite(financial.get("targetMeanPrice"))
        if mean_target is not None and mean_target <= 0:
            mean_target = None
        analyst_count = _count(financial.get("numberOfAnalystOpinions"))
        if not distribution and mean_target is None and analyst_count is None:
            raise NoDataError(f"{self.name}: no analyst data for {symbol}")
        return {
            "ticker": symbol,
            "distribution": distribution,
            "period": _CURRENT_PERIOD,
            "mean_target": mean_target,
            "analyst_count": analyst_count,
            "history": history,
            "source": self.name,
        }

    async def get_quote(self, ticker: str) -> dict[str, Any]:
        """Return the quote-level valuation fields Yahoo provides for ``ticker``.

        Only fields that are present and finite are included.

        Args:
            ticker: Yahoo symbol, including any exchange suffix (``SAP.DE``).

        Returns:
            ``{"ticker", ...}`` plus any of ``market_cap``, ``shares_outstanding``,
            ``forward_pe``, ``trailing_pe``, ``beta``, ``book_value`` and
            ``price_to_book`` (listing currency / ratios), ``trailing_eps``,
            ``forward_eps``, ``dividend_yield`` (decimal fraction, 0.0031 =
            0.31%), ``target_mean_price``, ``recommendation_mean`` (1 = strong
            buy … 5 = sell) and ``analyst_count``.

        Raises:
            RateLimitError: Yahoo returned HTTP 429.
            NoDataError: Unknown symbol or no usable field.
            ProviderError: Invalid symbol, transport failure, or malformed payload.
        """
        symbol = ticker.upper()
        result = await self._fetch_summary(symbol)
        quote: dict[str, Any] = {}
        for key, sources in _QUOTE_FIELDS:
            for module, field in sources:
                value = _finite(self._module(result, module).get(field))
                if value is not None:
                    quote[key] = value
                    break
        count = _count(self._module(result, "financialData").get("numberOfAnalystOpinions"))
        if count is not None:
            quote["analyst_count"] = count
        if not quote:
            raise NoDataError(f"{self.name}: no quote data for {symbol}")
        return {"ticker": symbol, **quote}
