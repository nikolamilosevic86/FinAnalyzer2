"""EDGAR provider tests (P0.6) — fixture-based, no live calls."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.ingestion.base import NoDataError
from app.ingestion.edgar import EdgarProvider

sys.path.insert(0, str(Path(__file__).parent / "fixtures" / "edgar"))
from company_tickers import COMPANY_FACTS, COMPANY_TICKERS  # noqa: E402


def _transport(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://www.sec.gov")


async def test_company_tickers_parses_cik_and_currency() -> None:
    """Universe parsing maps EDGAR records to company rows with CIK + USD."""
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        return httpx.Response(200, json=COMPANY_TICKERS)

    provider = EdgarProvider(client=_transport(handler))
    # The declared User-Agent is a client default (SEC fair-access policy).
    assert "FinAnalyzer2" in provider.client.headers.get("user-agent", "")

    universe = await provider.get_universe()

    assert len(universe) == 3
    nvda = next(row for row in universe if row["ticker"] == "NVDA")
    assert nvda["cik"] == "0001045810"
    assert nvda["name"] == "NVIDIA Corp"
    assert nvda["currency"] == "USD"


async def test_companyfacts_parses_statements_with_filed_at() -> None:
    """XBRL facts map to statement rows carrying filed_at (point-in-time)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "companyfacts" in str(request.url):
            return httpx.Response(200, json=COMPANY_FACTS)
        return httpx.Response(200, json=COMPANY_TICKERS)

    provider = EdgarProvider(client=_transport(handler))
    statements = await provider.get_statements("NVDA")

    revenues = [s for s in statements if s["concept"] == "Revenues"]
    assert len(revenues) == 2
    first = revenues[0]
    assert first["period_end"] == "2024-04-28"
    assert first["value"] == 26044000000
    assert first["filed_at"] == "2024-05-22"
    assert first["form"] == "10-Q"


async def test_missing_ticker_raises_no_data() -> None:
    """A CIK with no facts raises NoDataError, not a generic error."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "companyfacts" in str(request.url):
            return httpx.Response(200, json={"cik": 1, "entityName": "X", "facts": {}})
        # Ticker lookup: the unknown ticker is not in the file.
        return httpx.Response(200, json={})

    provider = EdgarProvider(client=_transport(handler))
    with pytest.raises(NoDataError):
        await provider.get_statements("ZZZZ")


async def test_http_error_raises_provider_error() -> None:
    """Non-200 responses raise ProviderError with the status code."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="service unavailable")

    provider = EdgarProvider(client=_transport(handler))
    from app.ingestion.base import ProviderError

    with pytest.raises(ProviderError, match="503"):
        await provider.get_universe()
