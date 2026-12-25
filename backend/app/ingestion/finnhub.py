"""Finnhub provider: news, analyst recommendations, insiders, calendar, peers.

Free tier (design §5.1): 60 calls/min, US-coverage domains only. European
tickers raise :class:`NoDataError` from the news/recommendation domains and
the chain falls back to yfinance (§5.1.5).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.ingestion.base import DataProvider, NoDataError, ProviderError, RateLimitError
from app.ingestion.ratelimit import RateLimiter

_BASE_URL = "https://finnhub.io"
# Free tier: 60 API calls/minute (documented hard cap; exceeding returns 429).
_CALLS_PER_MINUTE = 60

# SEC Form 4 transaction codes mapped to our tx_type vocabulary (design §5.2).
_TX_CODE_MAP = {
    "P": "buy",
    "S": "sell",
    "A": "other",  # grant/award
    "M": "other",  # option exercise
    "F": "sell",  # tax withholding
    "G": "other",  # gift
}


class FinnhubProvider(DataProvider):
    """Finnhub source for US news, recommendations, insiders, calendar, peers."""

    name = "finnhub"

    def __init__(self, client: httpx.AsyncClient | None = None, api_key: str = "") -> None:
        """Create the provider.

        Args:
            client: Optional pre-configured HTTP client (tests inject a mock).
            api_key: Finnhub API token; required (env-injected in production).

        Raises:
            ValueError: If ``api_key`` is empty — no accidental anonymous calls.
        """
        if not api_key:
            message = "FinnhubProvider requires an API token"
            raise ValueError(message)
        self._client = client or httpx.AsyncClient(base_url=_BASE_URL, timeout=30.0)
        self._api_key = api_key
        self._limiter = RateLimiter(rate_per_second=_CALLS_PER_MINUTE / 60.0)

    async def _get_json(self, path: str, params: dict[str, Any]) -> Any:
        """GET a JSON document with rate limiting and error mapping.

        The token is sent in the ``X-Finnhub-Token`` header, never in the URL, so
        request-URL logging cannot leak it. Transport failures and invalid JSON are
        :class:`ProviderError` (the provider chain then falls back).
        """
        await self._limiter.acquire()
        try:
            response = await self._client.get(
                path, params=params, headers={"X-Finnhub-Token": self._api_key}
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"finnhub: {type(exc).__name__} for {path}") from exc
        if response.status_code == 429:
            raise RateLimitError("finnhub: rate limited (HTTP 429)")
        if response.status_code != 200:
            raise ProviderError(f"finnhub: HTTP {response.status_code} for {path}")
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError(f"finnhub: invalid JSON for {path}") from exc

    async def get_news(self, ticker: str) -> list[dict[str, Any]]:
        """Return company news for ``ticker`` (US coverage)."""
        today = datetime.now(tz=UTC).date()
        payload = await self._get_json(
            "/api/v1/company-news",
            {"symbol": ticker.upper(), "from": f"{today.year}-01-01", "to": today.isoformat()},
        )
        if not isinstance(payload, list):
            raise ProviderError(f"finnhub: news schema violation for {ticker}")
        if not payload:
            raise NoDataError(f"finnhub: no news for {ticker}")
        news: list[dict[str, Any]] = []
        for item in payload:
            if not isinstance(item, dict) or not {"headline", "url", "id"} <= item.keys():
                raise ProviderError(f"finnhub: news schema violation for {ticker}")
            if not isinstance(item.get("datetime"), int | float):
                raise ProviderError(f"finnhub: news schema violation for {ticker}")
            news.append(
                {
                    "news_id": f"finnhub-{item['id']}",
                    "ticker": ticker.upper(),
                    "published_at": datetime.fromtimestamp(item["datetime"], tz=UTC).isoformat(),
                    "title": item["headline"],
                    "summary": item.get("summary"),
                    "url": item["url"],
                    "publisher": item.get("source"),
                    "source": "finnhub",
                    "hash": str(item["id"]),
                }
            )
        return news

    async def get_analyst_data(self, ticker: str) -> dict[str, Any]:
        """Return the latest rating distribution for ``ticker`` (US coverage)."""
        payload = await self._get_json("/api/v1/stock/recommendation", {"symbol": ticker.upper()})
        if not isinstance(payload, list):
            raise ProviderError(f"finnhub: recommendation schema violation for {ticker}")
        if not payload:
            raise NoDataError(f"finnhub: no recommendations for {ticker}")
        latest = payload[0]
        if not isinstance(latest, dict):
            raise ProviderError(f"finnhub: recommendation schema violation for {ticker}")
        return {
            "ticker": ticker.upper(),
            "distribution": {
                "strong_buy": latest.get("strongBuy", 0),
                "buy": latest.get("buy", 0),
                "hold": latest.get("hold", 0),
                "sell": latest.get("sell", 0),
                "strong_sell": latest.get("strongSell", 0),
            },
            "period": latest.get("period"),
            "source": "finnhub",
        }

    async def get_insider_tx(self, ticker: str) -> list[dict[str, Any]]:
        """Return insider transactions for ``ticker`` (US coverage)."""
        payload = await self._get_json(
            "/api/v1/stock/insider-transactions", {"symbol": ticker.upper()}
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("data", []), list):
            raise ProviderError(f"finnhub: insider schema violation for {ticker}")
        rows: list[dict[str, Any]] = []
        for tx in payload.get("data", []):
            if not isinstance(tx, dict):
                raise ProviderError(f"finnhub: insider schema violation for {ticker}")
            rows.append(
                {
                    "ticker": ticker.upper(),
                    "person": tx.get("name"),
                    "role": None,
                    "tx_type": _TX_CODE_MAP.get(tx.get("transactionCode", ""), "other"),
                    "shares": abs(tx.get("change", 0)),
                    "value": tx.get("transactionPrice"),
                    "tx_date": tx.get("transactionDate"),
                    "source": "finnhub",
                }
            )
        if not rows:
            raise NoDataError(f"finnhub: no insider transactions for {ticker}")
        return rows

    async def get_calendar(self, ticker: str) -> dict[str, Any]:
        """Return the next earnings event for ``ticker`` (US coverage)."""
        today = datetime.now(tz=UTC).date()
        payload = await self._get_json(
            "/api/v1/calendar/earnings",
            {"symbol": ticker.upper(), "from": today.isoformat(), "to": f"{today.year + 1}-12-31"},
        )
        if not isinstance(payload, dict) or not isinstance(
            payload.get("earningsCalendar", []), list
        ):
            raise ProviderError(f"finnhub: calendar schema violation for {ticker}")
        events = [e for e in payload.get("earningsCalendar", []) if isinstance(e, dict)]
        # Skip events without a parseable date — an undated event would
        # fail downstream validation; the next dated event is the answer.
        dated = [event for event in events if event.get("date")]
        if not dated:
            raise NoDataError(f"finnhub: no earnings calendar for {ticker}")
        event = dated[0]
        return {
            "ticker": ticker.upper(),
            "earnings_date": event.get("date"),
            "eps_estimate": event.get("epsEstimate"),
            "revenue_estimate": event.get("revenueEstimate"),
            "hour": event.get("hour"),
            "source": "finnhub",
        }

    async def get_peers(self, ticker: str) -> list[str]:
        """Return peer tickers for ``ticker``."""
        payload = await self._get_json("/api/v1/stock/peers", {"symbol": ticker.upper()})
        if not isinstance(payload, list):
            raise ProviderError(f"finnhub: peers schema violation for {ticker}")
        if not payload:
            raise NoDataError(f"finnhub: no peers for {ticker}")
        return [str(peer) for peer in payload]
