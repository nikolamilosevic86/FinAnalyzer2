"""SEC EDGAR provider: universe and XBRL statements (design §5.1).

Free, no-auth, documented 10 req/s limit. Requires a declared User-Agent per
SEC fair-access policy. The universe comes from
``company_tickers_exchange.json`` screened to listed exchanges; statements
come from the ``companyfacts`` API, aggregated into annual rows per
(fiscal period, statement type) matching the ``statement`` table.
"""

from __future__ import annotations

import asyncio
import math
from datetime import date, timedelta
from typing import Any

import httpx

from app.ingestion.base import DataProvider, NoDataError, ProviderError
from app.ingestion.ratelimit import RateLimiter

_BASE_URL = "https://www.sec.gov"
# XBRL JSON APIs (companyfacts) are served from data.sec.gov only.
_DATA_BASE_URL = "https://data.sec.gov"
# SEC fair-access policy: declare who you are.
_USER_AGENT = "FinAnalyzer2 research tool admin@finanalyzer2.dev"
_TICKER_FILE = "/files/company_tickers.json"
_TICKER_EXCHANGE_FILE = "/files/company_tickers_exchange.json"
_CIK_WIDTH = 10
# US universe screen (design §1 G1): Nasdaq + NYSE + AMEX (+ CBOE listings).
# OTC, TXSE and rows without an exchange are excluded. Compared casefolded.
_LISTED_EXCHANGES = frozenset(
    name.casefold()
    for name in ("Nasdaq", "NYSE", "NYSE American", "NYSE MKT", "NYSE Arca", "AMEX", "CBOE")
)
# Concept → statement type for the statement store (design §5.2 statement
# table; F-Score inputs in ``app/scoring/pillars/quality.py``).
_CONCEPT_STMT_TYPES: dict[str, str] = {
    "Revenues": "income",
    "RevenueFromContractWithCustomerExcludingAssessedTax": "income",
    "NetIncomeLoss": "income",
    "GrossProfit": "income",
    "OperatingIncomeLoss": "income",
    # Per-share amount; reported under the "USD/shares" unit key.
    "EarningsPerShareDiluted": "income",
    "Assets": "balance",
    "Liabilities": "balance",
    "StockholdersEquity": "balance",
    "AssetsCurrent": "balance",
    "LiabilitiesCurrent": "balance",
    "LongTermDebtNoncurrent": "balance",
    "CommonStockSharesOutstanding": "balance",
    # Altman Z-score input (retained earnings / total assets).
    "RetainedEarningsAccumulatedDeficit": "balance",
    "NetCashProvidedByUsedInOperatingActivities": "cashflow",
}
# Alias concepts: many filers report the same quantity under a different us-gaap
# tag (or only in the dei cover page). Per fiscal period the canonical concept
# wins; an alias is used only when the canonical one is absent *for that period*
# (aliases listed in priority order). Aliases never reach the store themselves.
_CONCEPT_ALIASES: dict[str, tuple[str, ...]] = {
    "Revenues": (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "RevenuesNetOfInterestExpense",
    ),
    "StockholdersEquity": (
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "EarningsPerShareDiluted": ("EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"),
    "CommonStockSharesOutstanding": (
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasic",
        "CommonStockSharesIssued",
    ),
}
_ALIAS_STMT_TYPES: dict[str, str] = {
    alias: _CONCEPT_STMT_TYPES[canonical]
    for canonical, aliases in _CONCEPT_ALIASES.items()
    for alias in aliases
    if alias not in _CONCEPT_STMT_TYPES
}
# Cover-page (dei) share count: the freshest figure, used for the latest period only.
_COVER_SHARES_CONCEPT = "EntityCommonStockSharesOutstanding"
_SHARES_CONCEPT = "CommonStockSharesOutstanding"
# A cover-page count belongs to the latest fiscal period if it is dated within this
# many days after that period ended (10-K filing window plus slack).
_COVER_MAX_LAG_DAYS = 220
# Concepts mapped into the statement store.
_STATEMENT_CONCEPTS = tuple(_CONCEPT_STMT_TYPES)
_REVENUE_CONCEPT = "Revenues"
_REVENUE_ASC606_CONCEPT = "RevenueFromContractWithCustomerExcludingAssessedTax"
_ANNUAL_FORM_PREFIX = "10-K"
_FULL_YEAR_FP = "FY"
# A full fiscal year spans ~52-53 weeks; tolerate calendar/53-week drift.
_ANNUAL_SPAN_MIN_DAYS = 350
_ANNUAL_SPAN_MAX_DAYS = 380
# Fiscal years returned per ticker (F-Score needs two; history for trends).
_MAX_FISCAL_YEARS = 5
_PERIOD_YEAR_CHARS = 4
# A fiscal year ending this close after New Year belongs to the previous year.
_FISCAL_YEAR_END_SLACK_DAYS = 7


# ML point-in-time facts (features-v2): field → us-gaap concepts in priority order.
# Flow concepts must span one fiscal year; balance-sheet concepts are instants.
ML_FLOW_CONCEPTS: dict[str, tuple[str, ...]] = {
    "revenue": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "RevenuesNetOfInterestExpense",
    ),
    "net_income": (
        "NetIncomeLoss",
        "ProfitLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ),
    "gross_profit": ("GrossProfit",),
    "cost_of_revenue": ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"),
    "rnd": ("ResearchAndDevelopmentExpense",),
    "operating_income": ("OperatingIncomeLoss",),
    "ocf": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment",),
    "wavg_shares": (
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasic",
    ),
}
ML_INSTANT_CONCEPTS: dict[str, tuple[str, ...]] = {
    "assets": ("Assets",),
    "liabilities": ("Liabilities",),
    "equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "assets_current": ("AssetsCurrent",),
    "liabilities_current": ("LiabilitiesCurrent",),
    "retained_earnings": ("RetainedEarningsAccumulatedDeficit",),
    "lt_debt": ("LongTermDebtNoncurrent", "LongTermDebt"),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",),
}
ML_COVER_SHARES = "cover_shares"


class EdgarProvider(DataProvider):
    """SEC EDGAR source for the US universe and XBRL statements."""

    name = "edgar"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        """Create the provider.

        Args:
            client: Optional pre-configured HTTP client (tests inject a mock
                transport). The declared User-Agent (SEC fair-access policy)
                is applied to whichever client is used.
        """
        self._client = client or httpx.AsyncClient(base_url=_BASE_URL, timeout=30.0)
        self._client.headers["User-Agent"] = _USER_AGENT
        # Documented SEC limit: 10 requests/second.
        self._limiter = RateLimiter(rate_per_second=10)
        # Ticker → zero-padded CIK, fetched once per provider instance.
        self._cik_map: dict[str, str] | None = None
        self._cik_lock = asyncio.Lock()

    @property
    def client(self) -> httpx.AsyncClient:
        """The underlying HTTP client (exposed for tests and health checks)."""
        return self._client

    async def _get_json(self, path: str) -> Any:
        """GET a JSON document with rate limiting and error mapping.

        Args:
            path: Path relative to the EDGAR base URL.

        Returns:
            The decoded JSON document.

        Raises:
            ProviderError: Transport failure, non-200 status, or invalid JSON.
        """
        await self._limiter.acquire()
        try:
            response = await self._client.get(path)
        except httpx.HTTPError as exc:
            raise ProviderError(f"edgar: fetch failed for {path}: {type(exc).__name__}") from exc
        if response.status_code == 404:
            # A definitive answer (e.g. a filer without XBRL facts): never worth a retry.
            raise NoDataError(f"edgar: no document at {path}")
        if response.status_code != 200:
            raise ProviderError(f"edgar: HTTP {response.status_code} for {path}")
        try:
            # companyfacts payloads are several MB: parse off the event loop.
            return await asyncio.to_thread(response.json)
        except ValueError as exc:
            raise ProviderError(f"edgar: invalid JSON for {path}") from exc

    async def get_universe(self) -> list[dict[str, Any]]:
        """Return the screened US universe from ``company_tickers_exchange.json``.

        Only names listed on Nasdaq, NYSE, NYSE American/AMEX or CBOE pass
        the screen (design §1 G1); OTC and exchange-less rows are dropped.
        Each row carries the zero-padded CIK (required for EDGAR joins), the
        listing exchange, and USD as the reporting currency.

        Returns:
            Rows with ticker, cik, name, exchange, sector (None), currency.

        Raises:
            ProviderError: The file is unreachable or malformed.
        """
        payload = await self._get_json(_TICKER_EXCHANGE_FILE)
        if not isinstance(payload, dict):
            raise ProviderError("edgar: malformed ticker exchange file")
        fields = payload.get("fields")
        data = payload.get("data")
        if not isinstance(fields, list) or not isinstance(data, list):
            raise ProviderError("edgar: malformed ticker exchange file")
        try:
            cik_idx, name_idx, ticker_idx, exchange_idx = (
                fields.index(column) for column in ("cik", "name", "ticker", "exchange")
            )
        except ValueError as exc:
            raise ProviderError("edgar: ticker exchange file missing columns") from exc

        universe: list[dict[str, Any]] = []
        for record in data:
            if not isinstance(record, list) or len(record) < len(fields):
                continue
            exchange = record[exchange_idx]
            ticker = record[ticker_idx]
            if not isinstance(exchange, str) or exchange.casefold() not in _LISTED_EXCHANGES:
                continue
            if not isinstance(ticker, str) or not ticker:
                continue
            universe.append(
                {
                    "ticker": ticker,
                    "cik": str(record[cik_idx]).zfill(_CIK_WIDTH),
                    "name": record[name_idx],
                    "exchange": exchange,
                    "sector": None,
                    "currency": "USD",
                }
            )
        return universe

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        """Return annual statement rows for ``ticker`` from ``companyfacts``.

        XBRL observations are aggregated into one row per (fiscal period,
        statement type): only full-year 10-K observations are kept, grouped
        by the calendar year of ``period_end`` (a 10-K carries prior-year
        comparatives under the same ``fy`` tag), and duplicates resolve to
        the latest filing (restatements win). Observations are read from
        every unit key, so values are in the concept's reporting unit (USD
        for monetary concepts, shares for share counts, USD/share for EPS).

        Args:
            ticker: US ticker as listed in the EDGAR ticker file.

        Returns:
            Up to the five most recent fiscal years, one row per statement
            type: ``ticker``, ``period`` (``FY{year}``), ``period_end``,
            ``stmt_type``, ``values`` (concept → number), ``filed_at`` (the
            point-in-time availability date, §6.1), ``form``, ``fy``, ``fp``.

        Raises:
            NoDataError: Unknown ticker, or no mapped annual facts.
            ProviderError: EDGAR is unreachable or returns an error.
        """
        cik = await self._cik_for(ticker)
        payload = await self._get_json(f"{_DATA_BASE_URL}/api/xbrl/companyfacts/CIK{cik}.json")
        facts = payload.get("facts", {}).get("us-gaap", {}) if isinstance(payload, dict) else {}
        if not facts:
            raise NoDataError(f"edgar: no facts for {ticker}")

        # Aggregation walks every XBRL observation (MBs of JSON): keep it off the loop.
        dei = payload.get("facts", {}).get("dei", {}) if isinstance(payload, dict) else {}
        return await asyncio.to_thread(_aggregate_statements, ticker, facts, dei)

    async def get_first_reported_facts(self, ticker: str) -> list[dict[str, Any]]:
        """Return every annual fact as first reported, with its original filing date.

        The point-in-time input of the ML model: for each (field, fiscal period end)
        the value from the *earliest* 10-K that carried it (later restatements are
        ignored — the market could not know them yet), across the whole filing
        history. Fields are the short names of :data:`ML_FLOW_CONCEPTS` and
        :data:`ML_INSTANT_CONCEPTS`, plus ``cover_shares`` (dei cover-page share
        count, dated on the count date).

        Args:
            ticker: US ticker as listed in the EDGAR ticker file.

        Returns:
            Rows ``{"concept", "period_end": date, "value": float, "filed_on": date}``.

        Raises:
            NoDataError: Unknown ticker or no facts.
            ProviderError: EDGAR is unreachable or returns an error.
        """
        cik = await self._cik_for(ticker)
        payload = await self._get_json(f"{_DATA_BASE_URL}/api/xbrl/companyfacts/CIK{cik}.json")
        facts = payload.get("facts", {}) if isinstance(payload, dict) else {}
        if not isinstance(facts, dict) or not facts:
            raise NoDataError(f"edgar: no facts for {ticker}")
        return await asyncio.to_thread(first_reported_facts, facts)

    async def _cik_for(self, ticker: str) -> str:
        """Resolve a ticker to its zero-padded CIK via the cached ticker file.

        The ~1 MB ticker file is fetched once per provider instance; the
        nightly sync resolves thousands of tickers against the same map.

        Raises:
            NoDataError: The ticker is not in the EDGAR ticker file.
            ProviderError: The ticker file is unreachable.
        """
        async with self._cik_lock:
            if self._cik_map is None:
                payload = await self._get_json(_TICKER_FILE)
                records = payload.values() if isinstance(payload, dict) else ()
                self._cik_map = {
                    str(record["ticker"]).upper(): str(record["cik_str"]).zfill(_CIK_WIDTH)
                    for record in records
                    if isinstance(record, dict) and "ticker" in record and "cik_str" in record
                }
        cik = self._cik_map.get(ticker.upper())
        if cik is None:
            raise NoDataError(f"edgar: unknown ticker {ticker}")
        return cik


def _aggregate_statements(
    ticker: str, facts: dict[str, Any], dei: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Aggregate us-gaap ``facts`` into annual statement rows (pure CPU work).

    Raises:
        NoDataError: No mapped annual concept was found.
    """
    # (period, concept) → latest annual observation.
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    stmt_types = {**_ALIAS_STMT_TYPES, **_CONCEPT_STMT_TYPES}
    for concept, concept_data in facts.items():
        if concept not in stmt_types or not isinstance(concept_data, dict):
            continue
        for unit_observations in concept_data.get("units", {}).values():
            for obs in unit_observations:
                if not _is_annual_observation(obs):
                    continue
                key = (_fiscal_period(str(obs["end"])), concept)
                prior = latest.get(key)
                if prior is None or _recency(obs) > _recency(prior):
                    latest[key] = obs

    _apply_cover_shares(latest, dei)
    _resolve_aliases(latest)
    periods = sorted({period for period, _ in latest}, reverse=True)[:_MAX_FISCAL_YEARS]
    rows: list[dict[str, Any]] = []
    for period in periods:
        by_type: dict[str, dict[str, dict[str, Any]]] = {}
        for (obs_period, concept), obs in latest.items():
            if obs_period == period:
                by_type.setdefault(_CONCEPT_STMT_TYPES[concept], {})[concept] = obs
        for stmt_type in sorted(by_type):
            rows.append(_statement_row(ticker, period, stmt_type, by_type[stmt_type]))
    if not rows:
        raise NoDataError(f"edgar: no mapped annual statement concepts for {ticker}")
    return rows


def _fiscal_period(end: str) -> str:
    """``FY{year}`` of a fiscal year ending on ``end`` (ISO date).

    52/53-week years can end in the first days of January (e.g. 2022-01-01 closes
    fiscal 2021); keying on the calendar year of ``end`` would merge two years.
    """
    try:
        day = date.fromisoformat(end) - timedelta(days=_FISCAL_YEAR_END_SLACK_DAYS)
    except ValueError:
        return f"FY{end[:_PERIOD_YEAR_CHARS]}"
    return f"FY{day.year}"


def _apply_cover_shares(
    latest: dict[tuple[str, str], dict[str, Any]], dei: dict[str, Any] | None
) -> None:
    """Register the newest cover-page share count against the latest fiscal period."""
    concept_data = (dei or {}).get(_COVER_SHARES_CONCEPT)
    if not isinstance(concept_data, dict) or not latest:
        return
    newest: dict[str, Any] | None = None
    for unit_observations in concept_data.get("units", {}).values():
        for obs in unit_observations:
            if not (isinstance(obs, dict) and _is_annual_observation(obs)):
                continue
            if newest is None or _recency(obs) > _recency(newest):
                newest = obs
    if newest is None:
        return
    period = max(period for period, _ in latest)
    period_end = max(str(obs["end"]) for (p, _), obs in latest.items() if p == period)
    try:
        lag = (date.fromisoformat(str(newest["end"])) - date.fromisoformat(period_end)).days
    except ValueError:
        return
    if 0 <= lag <= _COVER_MAX_LAG_DAYS:
        # Keep the filing date but anchor to the fiscal period: the cover date follows
        # year-end and would otherwise split one fiscal year into two period_ends.
        latest[(period, _COVER_SHARES_CONCEPT)] = {**newest, "end": period_end}


def _resolve_aliases(latest: dict[tuple[str, str], dict[str, Any]]) -> None:
    """Fill absent canonical concepts from their aliases (per period), then drop aliases."""
    periods = {period for period, _ in latest}
    for period in periods:
        for canonical, aliases in _CONCEPT_ALIASES.items():
            if (period, canonical) in latest:
                continue
            candidates = list(aliases)
            if canonical == _SHARES_CONCEPT:
                candidates.insert(0, _COVER_SHARES_CONCEPT)
            for alias in candidates:
                if (period, alias) in latest:
                    latest[(period, canonical)] = latest[(period, alias)]
                    break
    for key in [k for k in latest if k[1] in _ALIAS_STMT_TYPES or k[1] == _COVER_SHARES_CONCEPT]:
        del latest[key]


def _is_annual_observation(obs: Any) -> bool:
    """Whether an XBRL observation is a full-year 10-K value.

    Duration observations (with ``start``) must span ~one year; instant
    observations (balance-sheet concepts, no ``start``) qualify as-is.
    Non-numeric values are rejected (provider data is untrusted input).
    """
    if not isinstance(obs, dict):
        return False
    form = obs.get("form")
    value = obs.get("val")
    if not isinstance(form, str) or not form.startswith(_ANNUAL_FORM_PREFIX):
        return False
    if obs.get("fp") != _FULL_YEAR_FP:
        return False
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        end = date.fromisoformat(str(obs.get("end")))
        start_raw = obs.get("start")
        if start_raw is None:
            return True
        span_days = (end - date.fromisoformat(str(start_raw))).days
    except ValueError:
        return False
    return _ANNUAL_SPAN_MIN_DAYS <= span_days <= _ANNUAL_SPAN_MAX_DAYS


def _recency(obs: dict[str, Any]) -> tuple[str, str]:
    """Sort key preferring the latest filing, then the latest period end."""
    return (str(obs.get("filed") or ""), str(obs["end"]))


def _statement_row(
    ticker: str, period: str, stmt_type: str, observations: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Build one (period, stmt_type) statement row from its observations.

    Filing metadata (``filed_at``, ``form``, ``fy``, ``fp``) comes from the
    most recent observation so point-in-time joins use the date by which
    every value in the row was public.
    """
    values: dict[str, Any] = {concept: obs["val"] for concept, obs in observations.items()}
    if _REVENUE_CONCEPT not in values and _REVENUE_ASC606_CONCEPT in values:
        values[_REVENUE_CONCEPT] = values[_REVENUE_ASC606_CONCEPT]
    newest = max(observations.values(), key=_recency)
    return {
        "ticker": ticker,
        "period": period,
        "period_end": max(str(obs["end"]) for obs in observations.values()),
        "stmt_type": stmt_type,
        "values": values,
        "filed_at": newest.get("filed"),
        "form": newest.get("form"),
        "fy": newest.get("fy"),
        "fp": newest.get("fp"),
    }


def _observations(concept_data: Any) -> list[dict[str, Any]]:
    """Every observation of one concept across its unit keys (untrusted shapes skipped)."""
    if not isinstance(concept_data, dict) or not isinstance(concept_data.get("units"), dict):
        return []
    return [
        obs
        for unit_observations in concept_data["units"].values()
        if isinstance(unit_observations, list)
        for obs in unit_observations
        if isinstance(obs, dict)
    ]


def _first_reported(
    observations: list[tuple[int, dict[str, Any]]],
) -> dict[date, tuple[int, date, float]]:
    """Period end → (concept priority, filed, value): canonical concept first, then earliest."""
    best: dict[date, tuple[int, date, float]] = {}
    for priority, obs in observations:
        try:
            end = date.fromisoformat(str(obs["end"]))
            filed = date.fromisoformat(str(obs["filed"]))
        except (KeyError, ValueError):
            continue
        candidate = (priority, filed, float(obs["val"]))
        current = best.get(end)
        if current is None or candidate[:2] < current[:2]:
            best[end] = candidate
    return best


def first_reported_facts(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """Pure CPU part of :meth:`EdgarProvider.get_first_reported_facts`.

    Args:
        facts: The ``facts`` object of a companyfacts payload (``us-gaap``, ``dei``).

    Returns:
        First-reported annual facts (see the provider method for the row shape).
    """
    raw_gaap, raw_dei = facts.get("us-gaap"), facts.get("dei")
    gaap: dict[str, Any] = raw_gaap if isinstance(raw_gaap, dict) else {}
    dei: dict[str, Any] = raw_dei if isinstance(raw_dei, dict) else {}
    rows: list[dict[str, Any]] = []
    for field, concepts in {**ML_FLOW_CONCEPTS, **ML_INSTANT_CONCEPTS}.items():
        candidates = [
            (priority, obs)
            for priority, name in enumerate(concepts)
            for obs in _observations(gaap.get(name))
            if _is_annual_observation(obs) and (field not in ML_FLOW_CONCEPTS or "start" in obs)
        ]
        for end, (_, filed, value) in _first_reported(candidates).items():
            rows.append({"concept": field, "period_end": end, "value": value, "filed_on": filed})
    cover = [
        (0, obs)
        for obs in _observations(dei.get(_COVER_SHARES_CONCEPT))
        if isinstance(obs.get("val"), int | float)
        and not isinstance(obs.get("val"), bool)
        and obs["val"] > 0
    ]
    for end, (_, filed, value) in _first_reported(cover).items():
        rows.append(
            {"concept": ML_COVER_SHARES, "period_end": end, "value": value, "filed_on": filed}
        )
    return [row for row in rows if math.isfinite(row["value"])]
