"""Yahoo fundamentals-timeseries provider: annual statements for non-US names.

EDGAR only covers SEC filers, so European listings (``SAP.DE``, ``ASML.AS``)
need another source. This provider reads the public, cookie/crumb-free
``https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}``
endpoint with a browser ``User-Agent`` and maps Yahoo's ``annual*`` series to
the us-gaap concept names that :mod:`app.ingestion.edgar` emits, so the scoring
pillars and ``/company/{ticker}/financials`` read both sources identically.

The payload is untrusted ("error-as-data" defense, design §5.3): only finite
numeric 12-month observations are used; anything else is skipped, never
defaulted to zero. Failures map to the provider exception hierarchy so the
:class:`~app.ingestion.chain.ProviderChain` can fall back.
"""

from __future__ import annotations

import json
import math
import re
import time
from datetime import date, timedelta
from typing import Any, TypeGuard

import httpx

from app.ingestion.base import DataProvider, NoDataError, ProviderError, RateLimitError
from app.ingestion.ratelimit import RateLimiter

_BASE_URL = "https://query1.finance.yahoo.com"
_TIMESERIES_PATH = "/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}"
# A plain browser UA is all the timeseries endpoint requires (no cookie/crumb).
_USER_AGENT = "Mozilla/5.0"
_TIMEOUT_SECONDS = 20.0
_CALLS_PER_SECOND = 6.0
_HTTP_OK = 200
_HTTP_NOT_FOUND = 404
_HTTP_TOO_MANY_REQUESTS = 429
_SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9.\-^=]{1,20}$")
_ANNUAL_PERIOD_TYPE = "12M"
_MAX_FISCAL_YEARS = 5
# Start of the requested window (2017-07-14) — far enough back to cover 5 years.
_PERIOD1_EPOCH = 1_500_000_000
_PERIOD2_LEAD_SECONDS = 365 * 24 * 3600
_FISCAL_PERIOD = "FY"

_INCOME = "income"
_BALANCE = "balance"
_CASHFLOW = "cashflow"

# (us-gaap concept, statement type, Yahoo series in priority order).
_CONCEPTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Revenues", _INCOME, ("annualTotalRevenue", "annualOperatingRevenue")),
    ("NetIncomeLoss", _INCOME, ("annualNetIncome",)),
    ("GrossProfit", _INCOME, ("annualGrossProfit",)),
    ("OperatingIncomeLoss", _INCOME, ("annualOperatingIncome",)),
    ("EarningsPerShareDiluted", _INCOME, ("annualDilutedEPS", "annualBasicEPS")),
    ("Assets", _BALANCE, ("annualTotalAssets",)),
    ("Liabilities", _BALANCE, ("annualTotalLiabilitiesNetMinorityInterest",)),
    ("StockholdersEquity", _BALANCE, ("annualStockholdersEquity",)),
    ("AssetsCurrent", _BALANCE, ("annualCurrentAssets",)),
    ("LiabilitiesCurrent", _BALANCE, ("annualCurrentLiabilities",)),
    ("LongTermDebtNoncurrent", _BALANCE, ("annualLongTermDebt",)),
    ("CommonStockSharesOutstanding", _BALANCE, ("annualOrdinarySharesNumber",)),
    ("RetainedEarningsAccumulatedDeficit", _BALANCE, ("annualRetainedEarnings",)),
    (
        "NetCashProvidedByUsedInOperatingActivities",
        _CASHFLOW,
        ("annualOperatingCashFlow",),
    ),
)
_REQUESTED_TYPES = tuple(
    dict.fromkeys(series for _, _, serieses in _CONCEPTS for series in serieses)
)


def _is_number(value: Any) -> TypeGuard[int | float]:
    """True for real numbers (ints/floats, not bools)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


# A fiscal year ending this close after New Year belongs to the previous year
# (52/53-week years), matching the EDGAR provider.
_FISCAL_YEAR_END_SLACK_DAYS = 7


def _fiscal_year(end: date) -> int:
    """Fiscal year of a period ending on ``end``."""
    return (end - timedelta(days=_FISCAL_YEAR_END_SLACK_DAYS)).year


class _Observation:
    """One validated annual observation: value, as-of date and currency."""

    __slots__ = ("as_of", "currency", "value")

    def __init__(self, as_of: date, value: float, currency: str | None) -> None:
        self.as_of = as_of
        self.value = value
        self.currency = currency


def _parse_observation(item: Any) -> _Observation | None:
    """Validate one timeseries item; ``None`` if it is not a usable 12M value."""
    if not isinstance(item, dict) or item.get("periodType") != _ANNUAL_PERIOD_TYPE:
        return None
    reported = item.get("reportedValue")
    raw = reported.get("raw") if isinstance(reported, dict) else None
    if not _is_number(raw) or not math.isfinite(raw):
        return None
    as_of_text = item.get("asOfDate")
    if not isinstance(as_of_text, str):
        return None
    try:
        as_of = date.fromisoformat(as_of_text)
    except ValueError:
        return None
    currency = item.get("currencyCode")
    return _Observation(as_of, float(raw), currency if isinstance(currency, str) else None)


class YahooStatementsProvider(DataProvider):
    """Yahoo fundamentals-timeseries source for annual financial statements."""

    name = "yahoo_statements"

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

    async def _fetch_results(self, symbol: str) -> list[dict[str, Any]]:
        """GET and validate the timeseries ``result`` list for ``symbol``.

        Raises:
            RateLimitError: HTTP 429.
            NoDataError: HTTP 404, ``timeseries.error`` set, or empty result.
            ProviderError: Invalid symbol, transport failure, other non-200
                status, or a malformed/non-JSON body.
        """
        if not _SYMBOL_PATTERN.fullmatch(symbol):
            raise ProviderError(f"{self.name}: invalid symbol {symbol!r}")
        params = {
            "type": ",".join(_REQUESTED_TYPES),
            "merge": "false",
            "period1": str(_PERIOD1_EPOCH),
            "period2": str(int(time.time()) + _PERIOD2_LEAD_SECONDS),
        }
        await self._limiter.acquire()
        try:
            response = await self._client.get(
                _TIMESERIES_PATH.format(symbol=symbol),
                params=params,
                headers={"User-Agent": _USER_AGENT},
            )
        except httpx.HTTPError as exc:
            message = f"{self.name}: {type(exc).__name__} fetching {symbol}"
            raise ProviderError(message) from exc
        status = response.status_code
        if status == _HTTP_TOO_MANY_REQUESTS:
            raise RateLimitError(f"{self.name}: rate limited (HTTP 429) for {symbol}")
        if status == _HTTP_NOT_FOUND:
            raise NoDataError(f"{self.name}: unknown symbol {symbol}")
        try:
            body = response.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            if status != _HTTP_OK:
                raise ProviderError(f"{self.name}: HTTP {status} for {symbol}") from exc
            raise ProviderError(f"{self.name}: invalid JSON for {symbol}") from exc

        timeseries = body.get("timeseries") if isinstance(body, dict) else None
        if isinstance(timeseries, dict) and timeseries.get("error"):
            raise NoDataError(f"{self.name}: no statements for {symbol}")
        if status != _HTTP_OK:
            raise ProviderError(f"{self.name}: HTTP {status} for {symbol}")
        if not isinstance(timeseries, dict) or "result" not in timeseries:
            raise ProviderError(f"{self.name}: timeseries schema violation for {symbol}")
        results = timeseries["result"]
        if not results:
            raise NoDataError(f"{self.name}: empty timeseries result for {symbol}")
        if not isinstance(results, list) or not all(isinstance(entry, dict) for entry in results):
            raise ProviderError(f"{self.name}: timeseries schema violation for {symbol}")
        return results

    def _observations_by_series(
        self, results: list[dict[str, Any]], symbol: str
    ) -> dict[str, dict[int, _Observation]]:
        """Index usable 12M observations as ``{series: {calendar year: newest obs}}``.

        Raises:
            ProviderError: A requested series is present but not a list.
        """
        indexed: dict[str, dict[int, _Observation]] = {}
        for entry in results:
            for series in _REQUESTED_TYPES:
                if series not in entry:
                    continue
                items = entry[series]
                if not isinstance(items, list):
                    raise ProviderError(f"{self.name}: {series} is not a list for {symbol}")
                by_year = indexed.setdefault(series, {})
                for item in items:
                    obs = _parse_observation(item)
                    if obs is None:
                        continue
                    year = _fiscal_year(obs.as_of)
                    current = by_year.get(year)
                    if current is None or obs.as_of > current.as_of:
                        by_year[year] = obs
        return indexed

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        """Return up to five fiscal years of annual statements for ``ticker``.

        Row shape matches :meth:`EdgarProvider.get_statements`: one row per
        ``(period, stmt_type)`` holding at least one value, with ``values``
        keyed by us-gaap concept name (monetary values in the reporting
        currency, EPS per share, share counts in shares). ``Revenues`` falls
        back from Yahoo's ``TotalRevenue`` to ``OperatingRevenue`` and
        ``EarningsPerShareDiluted`` from ``DilutedEPS`` to ``BasicEPS``
        (per fiscal year); a concept with no value is simply absent.
        Fiscal years are grouped by the calendar year of the observation's
        ``asOfDate``. Yahoo supplies no filing dates, so ``filed_at`` and
        ``form`` are ``None``.

        Args:
            ticker: Yahoo symbol, including any exchange suffix (``SAP.DE``).

        Returns:
            Rows ordered by fiscal year ascending, then statement type.

        Raises:
            RateLimitError: Yahoo returned HTTP 429.
            NoDataError: Unknown symbol or no usable annual observations.
            ProviderError: Invalid symbol, transport failure, or malformed payload.
        """
        symbol = ticker.upper()
        results = await self._fetch_results(symbol)
        indexed = self._observations_by_series(results, symbol)

        years = sorted({year for by_year in indexed.values() for year in by_year})
        rows: list[dict[str, Any]] = []
        for year in years[-_MAX_FISCAL_YEARS:]:
            by_type: dict[str, dict[str, _Observation]] = {}
            for concept, stmt_type, serieses in _CONCEPTS:
                for series in serieses:
                    obs = indexed.get(series, {}).get(year)
                    if obs is not None:
                        by_type.setdefault(stmt_type, {})[concept] = obs
                        break
            for stmt_type in sorted(by_type):
                observations = by_type[stmt_type]
                newest = max(observations.values(), key=lambda obs: obs.as_of)
                rows.append(
                    {
                        "ticker": symbol,
                        "period": f"FY{year}",
                        "period_end": newest.as_of.isoformat(),
                        "stmt_type": stmt_type,
                        "values": {concept: obs.value for concept, obs in observations.items()},
                        "filed_at": None,
                        "form": None,
                        "fy": year,
                        "fp": _FISCAL_PERIOD,
                        "currency": newest.currency,
                    }
                )
        if not rows:
            raise NoDataError(f"{self.name}: no usable annual statements for {symbol}")
        return rows
