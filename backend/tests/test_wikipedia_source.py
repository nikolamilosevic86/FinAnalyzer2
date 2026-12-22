"""Wikipedia European constituent source tests (P0.10 review fix).

The live fetcher parses the Euro Stoxx 50 / DAX constituent tables from
Wikipedia's REST HTML API. Tests use a recorded HTML fixture — no live
calls.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.ingestion.base import ProviderError
from app.seeds.universe import WikipediaEuropeanSource, _parse_constituents

# Recorded-shape fixture: a wikitable with Ticker/Company/Country columns.
_WIKI_HTML = """
<html><body>
<table class="wikitable">
<tr><th>Ticker</th><th>Company</th><th>Country</th></tr>
<tr><td>ASML</td><td>ASML Holding</td><td>Netherlands</td></tr>
<tr><td>MC</td><td>LVMH</td><td>France</td></tr>
<tr><td>SAP</td><td>SAP</td><td>Germany</td></tr>
</table>
<table class="wikitable">
<tr><th>Symbol</th><th>Name</th><th>Country</th></tr>
<tr><td>AIR</td><td>Airbus</td><td>France</td></tr>
</table>
</body></html>
"""


def test_parse_constituents_extracts_rows_with_suffix() -> None:
    """Rows carry Yahoo-suffixed tickers, names, index label, EUR."""
    rows = _parse_constituents(_WIKI_HTML, index_label="eurostoxx50")

    tickers = {row["ticker"] for row in rows}
    assert {"ASML.AS", "MC.PA", "SAP.DE", "AIR.PA"} <= tickers
    asml = next(row for row in rows if row["ticker"] == "ASML.AS")
    assert asml["name"] == "ASML Holding"
    assert asml["index"] == "eurostoxx50"
    assert asml["currency"] == "EUR"


def test_parse_constituents_skips_rows_without_ticker_column() -> None:
    """Tables without a recognizable ticker column are skipped."""
    html = '<table class="wikitable"><tr><th>Company</th></tr><tr><td>X</td></tr></table>'
    assert _parse_constituents(html, index_label="dax") == []


def test_wikipedia_source_parses_both_pages() -> None:
    """The source fetches both pages and merges constituents."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_WIKI_HTML)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    source = WikipediaEuropeanSource(client=client)

    async def scenario() -> list[dict[str, Any]]:
        return await source.get_constituents()

    import asyncio

    rows = asyncio.run(scenario())
    # Both pages return the same fixture: 4 rows per page, 8 total.
    assert len(rows) == 8
    assert {row["index"] for row in rows} == {"eurostoxx50", "dax"}


def test_wikipedia_source_raises_on_http_error() -> None:
    """A non-200 response raises a typed ProviderError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    source = WikipediaEuropeanSource(client=client)

    import asyncio

    with pytest.raises(ProviderError, match="503"):
        asyncio.run(source.get_constituents())


def test_wikipedia_source_sets_user_agent() -> None:
    """The declared User-Agent (fair-access) is set on the client."""
    client = httpx.AsyncClient()
    source = WikipediaEuropeanSource(client=client)
    assert source._client.headers["User-Agent"].startswith("FinAnalyzer2")
