"""SEC EDGAR provider: universe and XBRL statements (design §5.1).

Free, no-auth, documented 10 req/s limit. Requires a declared User-Agent per
SEC fair-access policy. Statements come from the ``companyfacts`` API; the
nightly bulk ``companyfacts.zip`` path lands with the P1.2 sync job.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.ingestion.base import DataProvider, NoDataError, ProviderError
from app.ingestion.ratelimit import RateLimiter

_BASE_URL = "https://www.sec.gov"
# SEC fair-access policy: declare who you are.
_USER_AGENT = "FinAnalyzer2 research tool admin@finanalyzer2.dev"
# Concepts mapped into the statement store (design §5.2 statement table).
_STATEMENT_CONCEPTS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "NetIncomeLoss",
    "GrossProfit",
    "OperatingIncomeLoss",
    "Assets",
    "Liabilities",
    "StockholdersEquity",
    "NetCashProvidedByUsedInOperatingActivities",
)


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

    @property
    def client(self) -> httpx.AsyncClient:
        """The underlying HTTP client (exposed for tests and health checks)."""
        return self._client

    async def _get_json(self, path: str) -> Any:
        """GET a JSON document with rate limiting and error mapping."""
        await self._limiter.acquire()
        response = await self._client.get(path)
        if response.status_code != 200:
            raise ProviderError(f"edgar: HTTP {response.status_code} for {path}")
        return response.json()

    async def get_universe(self) -> list[dict[str, Any]]:
        """Return the US universe from ``company_tickers.json``.

        Each row carries the zero-padded CIK (required for EDGAR joins) and
        USD as the reporting currency (US-listed names).
        """
        payload = await self._get_json("/files/company_tickers.json")
        universe: list[dict[str, Any]] = []
        for record in payload.values():
            universe.append(
                {
                    "ticker": record["ticker"],
                    "cik": str(record["cik_str"]).zfill(10),
                    "name": record["title"],
                    "exchange": None,
                    "sector": None,
                    "currency": "USD",
                }
            )
        return universe

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        """Return XBRL fact rows for ``ticker`` from ``companyfacts``.

        Each row is one (concept, period) observation with its filing date —
        the ``filed_at`` that point-in-time feature construction (§6.1)
        depends on.
        """
        cik = await self._cik_for(ticker)
        payload = await self._get_json(f"/api/xbrl/companyfacts/CIK{cik}.json")
        facts = payload.get("facts", {}).get("us-gaap", {})
        if not facts:
            raise NoDataError(f"edgar: no facts for {ticker}")

        rows: list[dict[str, Any]] = []
        for concept, concept_data in facts.items():
            if concept not in _STATEMENT_CONCEPTS:
                continue
            for unit_observations in concept_data.get("units", {}).values():
                for obs in unit_observations:
                    rows.append(
                        {
                            "ticker": ticker,
                            "concept": concept,
                            "period_start": obs.get("start"),
                            "period_end": obs["end"],
                            "value": obs["val"],
                            "form": obs.get("form"),
                            "fy": obs.get("fy"),
                            "fp": obs.get("fp"),
                            "filed_at": obs.get("filed"),
                        }
                    )
        if not rows:
            raise NoDataError(f"edgar: no mapped statement concepts for {ticker}")
        return rows

    async def _cik_for(self, ticker: str) -> str:
        """Resolve a ticker to its zero-padded CIK via the ticker file."""
        payload = await self._get_json("/files/company_tickers.json")
        for record in payload.values():
            if record["ticker"].upper() == ticker.upper():
                return str(record["cik_str"]).zfill(10)
        raise NoDataError(f"edgar: unknown ticker {ticker}")
