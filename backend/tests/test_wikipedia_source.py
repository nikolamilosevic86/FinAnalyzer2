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
from app.seeds.universe import (
    WikipediaEuropeanSource,
    WikipediaNasdaq100Source,
    WikipediaSP500Source,
    _parse_constituents,
    _parse_nasdaq100,
    _parse_sp500,
)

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


# Recorded-shape fixture of the S&P 500 page (Parsoid HTML): the
# constituents table plus the "selected changes" table, which has no
# Symbol/GICS Sector columns and must be ignored.
_SP500_HTML = """
<html><body>
<table class="wikitable sortable" id="constituents"><tbody>
<tr><th>Symbol</th><th>Security</th><th>GICS Sector</th><th>GICS Sub-Industry</th>
<th>Headquarters Location</th><th>Date added</th><th>CIK</th><th>Founded</th></tr>
<tr><td><a rel="mw:ExtLink" href="https://www.nasdaq.com/market-activity/stocks/aapl"
 class="external text">AAPL</a></td><td><a href="./Apple_Inc.">Apple Inc.</a></td>
<td>Information Technology</td><td>Technology Hardware, Storage &amp; Peripherals</td>
<td>Cupertino, California</td><td>1982-11-30</td><td>0000320193</td><td>1977</td></tr>
<tr><td><a rel="mw:ExtLink" href="https://www.nyse.com/quote/XNYS:BRK.B"
 class="external text">BRK.B</a></td><td>Berkshire Hathaway</td><td>Financials</td>
<td>Multi-Sector Holdings</td><td>Omaha, Nebraska</td><td>2010-02-16</td>
<td>0001067983</td><td>1839</td></tr>
<tr><td>BF.B</td><td>Brown&#8211;Forman</td><td>Consumer Staples</td>
<td>Distillers &amp; Vintners</td><td>Louisville, Kentucky</td><td>1982-10-31</td>
<td>0000014693</td><td>1870</td></tr>
</tbody></table>
<table class="wikitable sortable" id="changes"><tbody>
<tr><th rowspan="2">Effective Date</th><th colspan="2">Added</th>
<th colspan="2">Removed</th><th rowspan="2">Reason</th></tr>
<tr><th>Ticker</th><th>Security</th><th>Ticker</th><th>Security</th></tr>
<tr><td>2024-12-23</td><td>APO</td><td>Apollo</td><td>QRVO</td><td>Qorvo</td><td>x</td></tr>
</tbody></table>
</body></html>
"""


def test_parse_sp500_extracts_symbol_and_gics_sector() -> None:
    """Constituent rows carry the symbol and GICS sector."""
    rows = _parse_sp500(_SP500_HTML)

    aapl = next(row for row in rows if row["ticker"] == "AAPL")
    assert aapl["sector"] == "Information Technology"
    assert len(rows) == 3  # the changes table is ignored


def test_parse_sp500_normalizes_share_class_dots_to_dashes() -> None:
    """Wikipedia "BRK.B" matches EDGAR "BRK-B" (dot → dash)."""
    tickers = {row["ticker"] for row in _parse_sp500(_SP500_HTML)}

    assert {"BRK-B", "BF-B"} <= tickers
    assert "BRK.B" not in tickers


def test_sp500_source_fetches_constituents_page() -> None:
    """The source fetches the S&P 500 page via the Wikimedia REST API."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, text=_SP500_HTML)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    source = WikipediaSP500Source(client=client)

    import asyncio

    rows = asyncio.run(source.get_constituents())
    assert seen == ["https://en.wikipedia.org/api/rest_v1/page/html/List_of_S%26P_500_companies"]
    assert len(rows) == 3
    assert source._client.headers["User-Agent"].startswith("FinAnalyzer2")


def test_sp500_source_raises_on_http_error() -> None:
    """A non-200 response raises a typed ProviderError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    source = WikipediaSP500Source(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    import asyncio

    with pytest.raises(ProviderError, match="503"):
        asyncio.run(source.get_constituents())


def test_sp500_source_maps_transport_error_to_provider_error() -> None:
    """Network failures surface as ProviderError, not raw httpx errors."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    source = WikipediaSP500Source(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    import asyncio

    with pytest.raises(ProviderError, match="wikipedia"):
        asyncio.run(source.get_constituents())


def test_sp500_source_raises_when_nothing_parses() -> None:
    """A page without a constituents table raises (fail closed)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><body>maintenance</body></html>")

    source = WikipediaSP500Source(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    import asyncio

    with pytest.raises(ProviderError):
        asyncio.run(source.get_constituents())


def _nasdaq_html(symbols: list[str]) -> str:
    """A constituents table shaped like the German Nasdaq-100 page (Symbol first)."""
    rows = "".join(f"<tr><td>{s}</td><td>Name {i}</td></tr>" for i, s in enumerate(symbols))
    return (
        '<table class="wikitable"><tr><th>Jahr</th><th>Schlussstand</th></tr>'
        "<tr><td>1985</td><td>132</td></tr></table>"
        f'<table class="wikitable"><tr><th>Symbol</th><th>Name</th></tr>{rows}</table>'
    )


_NASDAQ_SYMBOLS = [f"AB{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(90)]


def test_parse_nasdaq100_reads_the_symbol_column_and_splits_share_classes() -> None:
    """Dual share classes ("GOOG, GOOGL") yield one row each; other tables are ignored."""
    html = _nasdaq_html(["AAPL", "GOOG, GOOGL", "BRK.B", "MSFT[1]"])

    tickers = [row["ticker"] for row in _parse_nasdaq100(html)]

    assert tickers == ["AAPL", "GOOG", "GOOGL", "BRK-B", "MSFT"]


def test_nasdaq100_source_tries_the_next_page_when_one_is_unusable() -> None:
    """A page with too few rows (layout change) is skipped, not trusted."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host.startswith("de."):
            return httpx.Response(200, text=_nasdaq_html(["AAPL", "MSFT"]))
        return httpx.Response(200, text=_nasdaq_html(_NASDAQ_SYMBOLS))

    source = WikipediaNasdaq100Source(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )

    import asyncio

    rows = asyncio.run(source.get_constituents())

    assert len(rows) == len(_NASDAQ_SYMBOLS)
    assert calls[0].startswith("de.") and calls[1].startswith("es.")


def test_nasdaq100_source_raises_when_no_page_is_usable() -> None:
    """Fail closed: an implausibly short list must never replace the membership flags."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_nasdaq_html(["AAPL"]))

    source = WikipediaNasdaq100Source(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )

    import asyncio

    with pytest.raises(ProviderError):
        asyncio.run(source.get_constituents())


def test_parse_sp500_reads_the_date_added_column() -> None:
    """The index-entry date feeds point-in-time membership for ML training."""
    rows = {row["ticker"]: row for row in _parse_sp500(_SP500_HTML)}

    assert rows["AAPL"]["added"] == "1982-11-30"
    assert rows["BRK-B"]["added"] == "2010-02-16"
