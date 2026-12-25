"""Yahoo v8 chart provider: daily prices, dividends and FX closes (design §5.1).

Fallback price source so yfinance is never the sole source for a domain
(docs/data-sources.md). It calls the public, cookie/crumb-free endpoint
``https://query1.finance.yahoo.com/v8/finance/chart/{symbol}`` directly with
a browser ``User-Agent``. ``query2`` (used by yfinance's ``history()``) and
the crumb endpoint are frequently rate-limited, while ``query1`` chart calls
are not.

Every response is validated before use ("error-as-data" defense, §5.3):
array lengths must match the timestamp array, values must be numeric, and
bars without a close are dropped. Failures map to the provider exception
hierarchy so the :class:`~app.ingestion.chain.ProviderChain` can fall back.
"""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from typing import Any, TypeGuard
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.ingestion.base import (
    PRICE_PERIODS,
    DataProvider,
    NoDataError,
    ProviderError,
    RateLimitError,
)
from app.ingestion.ratelimit import RateLimiter

_BASE_URL = "https://query1.finance.yahoo.com"
_CHART_PATH = "/v8/finance/chart/{symbol}"
# A plain browser UA is all query1's chart endpoint requires (no cookie/crumb).
_USER_AGENT = "Mozilla/5.0"
_TIMEOUT_SECONDS = 20.0
# Probed: 60+ concurrent calls return 200; stay well below that (design §5.1.1).
_CALLS_PER_SECOND = 8.0
_PRICE_RANGE = "1y"
_FX_RANGE = "5d"
_INTERVAL = "1d"
_HTTP_OK = 200
_HTTP_TOO_MANY_REQUESTS = 429
_FX_SYMBOL_SUFFIX = "=X"
# Tickers (incl. exchange suffixes like ``SAP.DE``, indices like ``^GSPC``).
_SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9.\-^=]{1,20}$")
_FX_PAIR_PATTERN = re.compile(r"^[A-Z]{6}$")
_PRICE_FIELDS = ("open", "high", "low", "close")
# Dividend events: ``events=div`` adds ``result[0].events.dividends``.
_DIVIDEND_RANGE = "1y"
_DIVIDEND_EVENTS = "div"
# Long monthly history for ML training (decades of bars in one small response).
# Explicit bounds: ``range=max`` silently downgrades long histories to 3-month bars.
_HISTORY_START = datetime(1990, 1, 1, tzinfo=UTC)
_HISTORY_INTERVAL = "1mo"
_HISTORY_EVENTS = "div,split"


def _is_number(value: Any) -> TypeGuard[int | float]:
    """True for real numbers (ints/floats, not bools)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _to_decimal(value: int | float | None) -> Decimal | None:
    """Convert a validated cell to Decimal; ``None``/NaN/inf become ``None``."""
    if value is None or not math.isfinite(value):
        return None
    return Decimal(str(value))


def _exchange_tz(meta: dict[str, Any]) -> tzinfo:
    """Return the listing's exchange timezone from chart ``meta``.

    Prefers the IANA ``exchangeTimezoneName`` (DST-correct); falls back to the
    fixed ``gmtoffset`` (seconds east of UTC), then UTC.
    """
    name = meta.get("exchangeTimezoneName")
    if isinstance(name, str) and name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    offset = meta.get("gmtoffset")
    if _is_number(offset) and math.isfinite(offset):
        return timezone(timedelta(seconds=int(offset)))
    return UTC


def _month_start(day: date) -> date:
    """The first day of ``day``'s month."""
    return day.replace(day=1)


class YahooChartProvider(DataProvider):
    """Yahoo v8 chart endpoint source for daily prices and FX closes."""

    name = "yahoo_chart"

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

    async def _fetch_chart(
        self,
        symbol: str,
        range_: str | None,
        events: str | None = None,
        interval: str = _INTERVAL,
        period: tuple[int, int] | None = None,
    ) -> dict[str, Any]:
        """GET and validate the chart ``result[0]`` object for ``symbol``.

        Args:
            symbol: Yahoo symbol (``NVDA``, ``SAP.DE``, ``EURUSD=X``).
            range_: Yahoo range parameter (``1y``, ``5d``).
            events: Optional Yahoo ``events`` parameter (``div`` for dividends).
            interval: Bar interval (``1d`` daily, ``1mo`` monthly).
            period: Explicit ``(period1, period2)`` Unix bounds instead of ``range_``.

        Returns:
            The first chart result (``meta``, ``timestamp``, ``indicators``).

        Raises:
            RateLimitError: HTTP 429.
            NoDataError: ``chart.error`` set or no result (unknown symbol).
            ProviderError: Invalid symbol, transport failure, other non-200
                status, or a malformed/non-JSON body.
        """
        if not _SYMBOL_PATTERN.fullmatch(symbol):
            raise ProviderError(f"{self.name}: invalid symbol {symbol!r}")
        params: dict[str, str] = {"interval": interval}
        if period is not None:
            params["period1"], params["period2"] = str(period[0]), str(period[1])
        elif range_ is not None:
            params["range"] = range_
        if events is not None:
            params["events"] = events
        await self._limiter.acquire()
        try:
            response = await self._client.get(
                _CHART_PATH.format(symbol=symbol),
                params=params,
                headers={"User-Agent": _USER_AGENT},
            )
        except httpx.HTTPError as exc:
            message = f"{self.name}: {type(exc).__name__} fetching {symbol}"
            raise ProviderError(message) from exc
        if response.status_code == _HTTP_TOO_MANY_REQUESTS:
            raise RateLimitError(f"{self.name}: rate limited (HTTP 429) for {symbol}")
        try:
            body = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            if response.status_code != _HTTP_OK:
                message = f"{self.name}: HTTP {response.status_code} for {symbol}"
                raise ProviderError(message) from exc
            raise ProviderError(f"{self.name}: invalid JSON for {symbol}") from exc

        chart = body.get("chart") if isinstance(body, dict) else None
        if isinstance(chart, dict) and chart.get("error"):
            # Yahoo reports unknown/delisted symbols this way (often with 404).
            raise NoDataError(f"{self.name}: no chart data for {symbol}")
        if response.status_code != _HTTP_OK:
            raise ProviderError(f"{self.name}: HTTP {response.status_code} for {symbol}")
        if not isinstance(chart, dict) or "result" not in chart:
            raise ProviderError(f"{self.name}: chart schema violation for {symbol}")
        results = chart["result"]
        if not results:
            raise NoDataError(f"{self.name}: empty chart result for {symbol}")
        if not isinstance(results, list) or not isinstance(results[0], dict):
            raise ProviderError(f"{self.name}: chart schema violation for {symbol}")
        result: dict[str, Any] = results[0]
        return result

    def _series(self, values: Any, length: int, symbol: str, field: str) -> list[Any]:
        """Validate one indicator array: a list of numbers/nulls of ``length``.

        Raises:
            ProviderError: Wrong type, length mismatch, or non-numeric entry.
        """
        if not isinstance(values, list):
            raise ProviderError(f"{self.name}: {field} is not a list for {symbol}")
        if len(values) != length:
            raise ProviderError(f"{self.name}: {field} length mismatch for {symbol}")
        for value in values:
            if value is not None and not _is_number(value):
                raise ProviderError(f"{self.name}: non-numeric {field} for {symbol}")
        return values

    def _parse_bars(self, result: dict[str, Any], symbol: str) -> list[dict[str, Any]]:
        """Turn a validated chart result into price rows (null-close bars dropped).

        Raises:
            NoDataError: No bar has a usable close.
            ProviderError: Schema violation (missing keys, length/type mismatch).
        """
        meta = result.get("meta") or {}
        timestamps = result.get("timestamp")
        indicators = result.get("indicators")
        if timestamps is None:
            raise NoDataError(f"{self.name}: no bars for {symbol}")
        if not isinstance(meta, dict) or not isinstance(indicators, dict):
            raise ProviderError(f"{self.name}: chart schema violation for {symbol}")
        try:
            quote = indicators["quote"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{self.name}: missing quote series for {symbol}") from exc
        if not isinstance(quote, dict):
            raise ProviderError(f"{self.name}: chart schema violation for {symbol}")

        length = len(timestamps) if isinstance(timestamps, list) else -1
        self._series(timestamps, length, symbol, "timestamp")
        if any(stamp is None for stamp in timestamps):
            raise ProviderError(f"{self.name}: null timestamp for {symbol}")
        series = {
            field: self._series(quote.get(field), length, symbol, field) for field in _PRICE_FIELDS
        }
        volumes = self._series(quote.get("volume"), length, symbol, "volume")
        adj_block = indicators.get("adjclose")
        adj_closes: list[Any] = series["close"]
        if adj_block:
            try:
                raw_adj = adj_block[0]["adjclose"]
            except (KeyError, IndexError, TypeError) as exc:
                raise ProviderError(f"{self.name}: malformed adjclose for {symbol}") from exc
            adj_closes = self._series(raw_adj, length, symbol, "adjclose")

        exchange_tz = _exchange_tz(meta)
        rows: list[dict[str, Any]] = []
        for index, stamp in enumerate(timestamps):
            close = _to_decimal(series["close"][index])
            if close is None:
                continue  # incomplete/halted bar — not data
            volume = volumes[index]
            rows.append(
                {
                    "ticker": symbol.upper(),
                    "date": datetime.fromtimestamp(stamp, tz=exchange_tz).date().isoformat(),
                    "open": _to_decimal(series["open"][index]),
                    "high": _to_decimal(series["high"][index]),
                    "low": _to_decimal(series["low"][index]),
                    "close": close,
                    "adj_close": _to_decimal(adj_closes[index]) or close,
                    # Yahoo reports null/0 volume for FX and some thin listings.
                    "volume": int(volume) if volume is not None and math.isfinite(volume) else 0,
                }
            )
        if not rows:
            raise NoDataError(f"{self.name}: all bars lack a close for {symbol}")
        return rows

    async def get_prices(self, ticker: str, period: str = _PRICE_RANGE) -> list[dict[str, Any]]:
        """Return daily OHLCV bars for ``ticker`` (default one year; ``period`` up to 10y/max).

        Row shape matches :meth:`YFinanceProvider.get_prices`: ``ticker``,
        ``date`` (ISO, local trading date of the listing's exchange),
        ``open``/``high``/``low``/``close``/``adj_close`` (``Decimal``, in the
        listing's trading currency), and ``volume`` (shares, ``int``).
        ``adj_close`` is the split/dividend-adjusted close when Yahoo supplies
        it, else the raw close.

        Args:
            ticker: Yahoo symbol, including any exchange suffix (``SAP.DE``).

        Returns:
            Bars in chronological order; bars with a null close are dropped.

        Raises:
            RateLimitError: Yahoo returned HTTP 429.
            NoDataError: Unknown symbol or no usable bars.
            ProviderError: Transport failure or malformed payload.
        """
        if period not in PRICE_PERIODS:
            raise ProviderError(f"{self.name}: unsupported period {period!r}")
        result = await self._fetch_chart(ticker.upper(), period)
        return self._parse_bars(result, ticker)

    async def get_dividends(self, ticker: str) -> list[dict[str, Any]]:
        """Return the cash dividends paid by ``ticker`` over the last year.

        Args:
            ticker: Yahoo symbol, including any exchange suffix (``SAP.DE``).

        Returns:
            Chronological rows ``{"date": ISO ex-date (exchange-local),
            "amount": Decimal per share, listing currency}``. An empty list
            is valid data: the security paid no dividend in the window.

        Raises:
            RateLimitError: Yahoo returned HTTP 429.
            NoDataError: Unknown symbol (``chart.error``) or empty result.
            ProviderError: Transport failure or malformed dividend events.
        """
        symbol = ticker.upper()
        result = await self._fetch_chart(symbol, _DIVIDEND_RANGE, events=_DIVIDEND_EVENTS)
        events = result.get("events") or {}
        if not isinstance(events, dict):
            raise ProviderError(f"{self.name}: malformed dividend events for {symbol}")
        meta = result.get("meta")
        exchange_tz = _exchange_tz(meta if isinstance(meta, dict) else {})
        rows = self._dividend_events(events, symbol)
        return [
            {
                "date": datetime.fromtimestamp(stamp, tz=exchange_tz).date().isoformat(),
                "amount": amount,
            }
            for stamp, amount in rows
        ]

    async def get_monthly_history(self, ticker: str) -> dict[str, Any]:
        """Return the monthly price history since 1990 with dividends and splits (ML input).

        Args:
            ticker: Yahoo symbol, including any exchange suffix (``SAP.DE``).

        Returns:
            ``{"bars": [...], "splits": [...]}``. Bars are one per calendar month
            (the latest bar of a month wins — Yahoo appends the current month's
            running bar): ``month`` (first day, date), ``close`` (split-adjusted),
            ``adj_close`` (split- and dividend-adjusted), ``high`` (or None) and
            ``dividend`` (cash per share paid that month, 0.0 if none). Splits are
            ``{"date": date, "ratio": new shares per old share}``, oldest first.

        Raises:
            RateLimitError: Yahoo returned HTTP 429.
            NoDataError: Unknown symbol or no usable bars.
            ProviderError: Transport failure or malformed payload/events.
        """
        symbol = ticker.upper()
        now = datetime.now(UTC) + timedelta(days=1)
        result = await self._fetch_chart(
            symbol,
            None,
            events=_HISTORY_EVENTS,
            interval=_HISTORY_INTERVAL,
            period=(int(_HISTORY_START.timestamp()), int(now.timestamp())),
        )
        meta = result.get("meta")
        granularity = meta.get("dataGranularity") if isinstance(meta, dict) else None
        if granularity not in (None, _HISTORY_INTERVAL):
            raise ProviderError(
                f"{self.name}: got {granularity!r} bars instead of monthly for {symbol}"
            )
        exchange_tz = _exchange_tz(meta if isinstance(meta, dict) else {})
        events = result.get("events") or {}
        if not isinstance(events, dict):
            raise ProviderError(f"{self.name}: malformed events for {symbol}")
        dividends: dict[date, float] = {}
        for stamp, amount in self._dividend_events(events, symbol):
            month = _month_start(datetime.fromtimestamp(stamp, tz=exchange_tz).date())
            dividends[month] = dividends.get(month, 0.0) + float(amount)
        bars: dict[date, dict[str, Any]] = {}
        for row in self._parse_bars(result, symbol):
            month = _month_start(date.fromisoformat(row["date"]))
            bars[month] = {
                "month": month,
                "close": float(row["close"]),
                "adj_close": float(row["adj_close"]),
                "high": None if row["high"] is None else float(row["high"]),
                "dividend": dividends.get(month, 0.0),
            }
        return {
            "bars": [bars[month] for month in sorted(bars)],
            "splits": self._split_events(events, symbol, exchange_tz),
        }

    def _dividend_events(self, events: dict[str, Any], symbol: str) -> list[tuple[float, Decimal]]:
        """Validated ``(timestamp, amount)`` dividend events, oldest first."""
        raw = events.get("dividends") or {}
        if not isinstance(raw, dict):
            raise ProviderError(f"{self.name}: malformed dividend events for {symbol}")
        rows: list[tuple[float, Decimal]] = []
        for event in raw.values():
            if not isinstance(event, dict):
                raise ProviderError(f"{self.name}: malformed dividend event for {symbol}")
            amount, stamp = event.get("amount"), event.get("date")
            if not (_is_number(amount) and math.isfinite(amount) and amount >= 0):
                raise ProviderError(f"{self.name}: non-numeric dividend amount for {symbol}")
            if not (_is_number(stamp) and math.isfinite(stamp)):
                raise ProviderError(f"{self.name}: non-numeric dividend date for {symbol}")
            rows.append((float(stamp), Decimal(str(amount))))
        return sorted(rows, key=lambda row: row[0])

    def _split_events(
        self, events: dict[str, Any], symbol: str, exchange_tz: tzinfo
    ) -> list[dict[str, Any]]:
        """Validated split events ``{"date", "ratio"}``, oldest first."""
        raw = events.get("splits") or {}
        if not isinstance(raw, dict):
            raise ProviderError(f"{self.name}: malformed split events for {symbol}")
        splits: list[dict[str, Any]] = []
        for event in raw.values():
            if not isinstance(event, dict):
                raise ProviderError(f"{self.name}: malformed split event for {symbol}")
            stamp, numerator, denominator = (
                event.get("date"),
                event.get("numerator"),
                event.get("denominator"),
            )
            if not (
                _is_number(stamp)
                and _is_number(numerator)
                and _is_number(denominator)
                and all(math.isfinite(v) for v in (stamp, numerator, denominator))
            ):
                raise ProviderError(f"{self.name}: non-numeric split event for {symbol}")
            if numerator <= 0 or denominator <= 0:
                raise ProviderError(f"{self.name}: invalid split ratio for {symbol}")
            splits.append(
                {
                    "date": datetime.fromtimestamp(stamp, tz=exchange_tz).date(),
                    "ratio": float(numerator) / float(denominator),
                }
            )
        return sorted(splits, key=lambda split: split["date"])

    async def get_fx_rates(self, pairs: list[str]) -> dict[str, Decimal]:
        """Return the latest daily close for each currency pair.

        A pair ``EURUSD`` is fetched as Yahoo symbol ``EURUSD=X``; the rate is
        the units of quote currency (USD) per one unit of base currency (EUR).

        Args:
            pairs: Six-letter currency pairs (e.g. ``["EURUSD", "GBPUSD"]``).

        Returns:
            ``{pair: rate}``; pairs Yahoo has no data for are omitted.

        Raises:
            RateLimitError: Yahoo returned HTTP 429 for any pair.
            NoDataError: No requested pair returned a rate.
            ProviderError: Invalid pair, transport failure, or malformed payload.
        """
        rates: dict[str, Decimal] = {}
        for pair in pairs:
            if not _FX_PAIR_PATTERN.fullmatch(pair):
                raise ProviderError(f"{self.name}: invalid FX pair {pair!r}")
            symbol = f"{pair}{_FX_SYMBOL_SUFFIX}"
            try:
                bars = self._parse_bars(await self._fetch_chart(symbol, _FX_RANGE), symbol)
            except RateLimitError:
                raise
            except NoDataError:
                continue
            rates[pair] = bars[-1]["close"]
        if not rates:
            raise NoDataError(f"{self.name}: no FX rates for {', '.join(pairs)}")
        return rates
