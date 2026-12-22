"""Universe seed job (P0.10): EDGAR + European index lists → company rows.

Upserts the tracked universe from two sources:

- **US**: SEC EDGAR ``company_tickers.json`` (via
  :class:`~app.ingestion.edgar.EdgarProvider`) — S&P 500-scale screen,
  USD reporting currency, CIK retained for EDGAR joins.
- **European**: Euro Stoxx 50 + DAX constituent lists (design §5.1.5) —
  EUR reporting currency, index-membership flags set.

Semantics:

- **Upsert**: existing rows get name/cik/currency/index flags refreshed;
  fields not owned by the seed (e.g. ``sector`` from yfinance profiles)
  are left untouched.
- **Idempotent**: re-running produces no duplicates and no state resets.
- **Delisted tickers are flagged, never deleted** (``active = false``) —
  price/news history must survive (implementation plan P0.10).
"""

from __future__ import annotations

import re
from typing import Any, Protocol

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company
from app.ingestion.edgar import EdgarProvider

# Wikipedia pages holding the constituent tables (design §5.1.5).
_WIKIPEDIA_SOURCES: tuple[tuple[str, str], ...] = (
    # (page, index label)
    ("Euro_Stoxx_50", "eurostoxx50"),
    ("DAX", "dax"),
)

# Yahoo-style suffix per listing country: European tickers on Wikipedia are
# bare names; yfinance needs the exchange suffix (§5.1.5 EU paths).
_COUNTRY_SUFFIX = {
    "France": "PA",
    "Germany": "DE",
    "Netherlands": "AS",
    "Spain": "MC",
    "Italy": "MI",
    "Belgium": "BR",
    "Finland": "HE",
    "Sweden": "ST",
    "Ireland": "IR",
    "Luxembourg": "LX",
    "Austria": "VI",
    "Denmark": "CO",
    "Norway": "OL",
    "Switzerland": "SW",
    "Portugal": "LS",
    "Greece": "AT",
}

_WIKI_BASE = "https://en.wikipedia.org/api/rest_v1/page/html"
_USER_AGENT = "FinAnalyzer2 research tool admin@finanalyzer2.dev"


# Protocol for the European constituent source (Wikipedia lists in
# production; stubbed in tests). Keeps the seed job decoupled from HTTP.
class EuropeanSource(Protocol):
    """Source of Euro Stoxx 50 / DAX constituent rows."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Return rows with ticker, name, index, currency."""
        ...


class WikipediaEuropeanSource:
    """Euro Stoxx 50 + DAX constituent lists from Wikipedia index pages.

    Parses the constituents tables on the two index pages via the
    Wikimedia REST HTML API (free, no auth; declared User-Agent). Rows
    carry the Yahoo-suffixed ticker, company name, index label, and EUR
    reporting currency (all Euro Stoxx 50 / DAX names report in EUR).
    """

    name = "wikipedia"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        """Create the source.

        Args:
            client: Optional HTTP client (tests inject a mock transport).
                The Wikimedia REST API answers with 307 redirects on some
                page titles, so redirects are followed by default.
        """
        self._client = client or httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        self._client.headers["User-Agent"] = _USER_AGENT

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Fetch and parse both index constituent tables.

        Returns:
            One row per constituent: ticker (Yahoo-suffixed), name, index
            label, and currency (EUR).

        Raises:
            ProviderError: A page is unreachable or nothing parses.
        """
        from app.ingestion.base import ProviderError

        rows: list[dict[str, Any]] = []
        for page, index_label in _WIKIPEDIA_SOURCES:
            try:
                response = await self._client.get(f"{_WIKI_BASE}/{page}")
            except httpx.HTTPError as exc:
                raise ProviderError(f"wikipedia: fetch failed for {page}: {exc}") from exc
            if response.status_code != 200:
                raise ProviderError(f"wikipedia: HTTP {response.status_code} for {page}")
            rows.extend(_parse_constituents(response.text, index_label=index_label))
        if not rows:
            raise ProviderError("wikipedia: no constituents parsed from either page")
        return rows


def _parse_constituents(html: str, *, index_label: str) -> list[dict[str, Any]]:
    """Parse constituent rows (ticker, name, country) from a wiki page.

    The pages embed a ``wikitable`` whose rows contain the company name
    and ticker symbol; the parser is deliberately tolerant of column-order
    changes: it matches keywords against the raw ``<th>`` cell texts (not
    flattened tokens — multi-word headers like "main listing name" would
    otherwise mis-map columns).
    """
    tables = re.findall(r"<table[^>]*wikitable(.*?)</table>", html, flags=re.DOTALL | re.IGNORECASE)
    constituents: list[dict[str, Any]] = []
    for table in tables:
        header_match = re.search(r"<tr[^>]*>(.*?)</tr>", table, flags=re.DOTALL)
        if header_match is None:
            continue
        header_cells = re.findall(r"<th[^>]*>(.*?)</th>", header_match.group(1), flags=re.DOTALL)
        headers = [re.sub(r"<[^>]+>", " ", cell).lower().strip() for cell in header_cells]
        ticker_col = _find_column(headers, ("ticker", "symbol"))
        name_col = _find_column(headers, ("company", "name"))
        country_col = _find_column(headers, ("country", "headquarters", "registered office"))
        if ticker_col is None or name_col is None:
            continue
        body_rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table, flags=re.DOTALL)[1:]
        for body_row in body_rows:
            cells = [
                re.sub(r"<[^>]+>", "", cell).strip()
                for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", body_row, flags=re.DOTALL)
            ]
            if len(cells) <= max(ticker_col, name_col):
                continue
            # Wiki tickers are already Yahoo-suffixed ("ADS.DE") or bare
            # exchange-prefixed ("FWB:ADS") — normalize to the symbol part.
            raw_cell = cells[ticker_col]
            raw_ticker = raw_cell.split(":")[-1].strip()
            name = cells[name_col]
            if not raw_ticker or not name:
                continue
            country = (
                cells[country_col] if country_col is not None and country_col < len(cells) else ""
            )
            # Tickers may already carry a Yahoo suffix; only append one for
            # bare tickers based on the row's country.
            ticker = (
                raw_ticker
                if "." in raw_ticker
                else f"{raw_ticker}.{suffix}"
                if (suffix := _COUNTRY_SUFFIX.get(country, ""))
                else raw_ticker
            )
            constituents.append(
                {
                    "ticker": ticker,
                    "name": name,
                    "index": index_label,
                    "currency": "EUR",
                }
            )
    return constituents


def _find_column(headers: list[str], keywords: tuple[str, ...]) -> int | None:
    """Find the first header cell whose text contains a keyword."""
    for index, header in enumerate(headers):
        if any(keyword in header for keyword in keywords):
            return index
    return None


async def seed_universe(
    session: AsyncSession,
    *,
    edgar: EdgarProvider | None = None,
    european: EuropeanSource | None = None,
) -> int:
    """Upsert the full universe and deactivate missing tickers.

    Args:
        session: Active async database session.
        edgar: EDGAR provider (defaults to a real :class:`EdgarProvider`).
        european: European constituent source (defaults to Wikipedia).

    Returns:
        The number of active company rows after the seed.
    """
    edgar = edgar or EdgarProvider()
    european = european or WikipediaEuropeanSource()

    us_rows = await edgar.get_universe()
    eu_rows = await european.get_constituents()

    existing = {row.ticker: row for row in (await session.execute(select(Company))).scalars().all()}

    seen: set[str] = set()
    for row in us_rows:
        ticker = row["ticker"].upper()
        seen.add(ticker)
        _upsert(
            session,
            existing,
            ticker=ticker,
            fields={
                "name": row["name"],
                "cik": row.get("cik"),
                "exchange": row.get("exchange"),
                "sector": row.get("sector"),
                "currency": row.get("currency", "USD"),
                "is_sp500": True,
                "active": True,
            },
        )

    for row in eu_rows:
        ticker = row["ticker"].upper()
        seen.add(ticker)
        fields = {
            "name": row["name"],
            "currency": row.get("currency", "EUR"),
            "active": True,
            "is_sp500": False,
            "is_eurostoxx50": row.get("index") == "eurostoxx50",
            "is_dax": row.get("index") == "dax",
        }
        # A US-listed European name (e.g. ADR) keeps its EDGAR identity.
        if ticker in existing and existing[ticker].cik:
            fields["cik"] = existing[ticker].cik
        # Index flags are OR-merged: a ticker in both lists (17 DAX members
        # are also Euro Stoxx 50 members) keeps both flags.
        prior = existing.get(ticker)
        if prior is not None:
            if prior.is_eurostoxx50:
                fields["is_eurostoxx50"] = True
            if prior.is_dax:
                fields["is_dax"] = True
        _upsert(session, existing, ticker=ticker, fields=fields)

    # Delisted tickers: flag inactive, never delete (history must survive).
    delisted = [t for t in existing if t not in seen]
    if delisted:
        await session.execute(
            update(Company).where(Company.ticker.in_(delisted)).values(active=False)
        )

    await session.commit()
    return len(
        (await session.execute(select(Company).where(Company.active.is_(True)))).scalars().all()
    )


def _upsert(
    session: AsyncSession,
    existing: dict[str, Company],
    *,
    ticker: str,
    fields: dict[str, Any],
) -> None:
    """Insert or update one company row with the given fields.

    ``None`` values never overwrite an existing non-null value: the seed
    owns identity fields (name, cik, currency, index flags) but enrichment
    fields (sector, exchange, industry) come from other sources (yfinance
    profiles) and must survive re-seeding.

    Newly inserted rows are registered in ``existing`` so a ticker that
    appears in both European index lists (17 DAX members are also Euro
    Stoxx 50 members) is updated on the second occurrence, not re-inserted.
    """
    row = existing.get(ticker)
    if row is None:
        row = Company(ticker=ticker, **fields)
        session.add(row)
        existing[ticker] = row
        return
    for key, value in fields.items():
        if value is None and getattr(row, key) is not None:
            continue
        setattr(row, key, value)
