"""Universe seed job (P0.10): EDGAR + European index lists → company rows.

Upserts the tracked universe from two sources:

- **US**: SEC EDGAR ``company_tickers_exchange.json`` (via
  :class:`~app.ingestion.edgar.EdgarProvider`) screened to Nasdaq + NYSE +
  AMEX (+ CBOE) listings — USD reporting currency, CIK retained for EDGAR
  joins. S&P 500 membership (``is_sp500``) and GICS sector come from the
  Wikipedia constituent list (:class:`WikipediaSP500Source`).
- **Nasdaq-100**: membership (``is_nasdaq100``) from the Wikipedia constituent
  list (:class:`WikipediaNasdaq100Source`).
- **European**: Euro Stoxx 50 + DAX constituent lists (design §5.1.5) —
  EUR reporting currency, index-membership flags set.

The S&P 500 + Nasdaq-100 + Euro Stoxx 50 + DAX members form the **core
universe** (:mod:`app.universe`, a few hundred names); the rest of the
EDGAR screen stays available for the optional full-universe analysis.

Semantics:

- **Upsert**: existing rows get name/cik/currency/index flags refreshed;
  ``None`` never overwrites enrichment fields (e.g. ``industry`` from
  yfinance profiles). S&P 500 members get the list's GICS sector.
- **Fail closed on index membership**: if the S&P 500 or Nasdaq-100 list is
  unavailable, the existing flags are kept (warning logged).
- **Idempotent**: re-running produces no duplicates and no state resets.
- **Delisted tickers are flagged, never deleted** (``active = false``) —
  price/news history must survive (implementation plan P0.10).
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date
from typing import Any, Protocol

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company
from app.ingestion.base import ProviderError
from app.ingestion.edgar import EdgarProvider

logger = get_logger(__name__)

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
# The English Nasdaq-100 article lists company names only; the German and Spanish
# articles carry the ticker symbols (tried in order).
_NASDAQ100_PAGES: tuple[str, ...] = (
    "https://de.wikipedia.org/api/rest_v1/page/html/NASDAQ-100",
    "https://es.wikipedia.org/api/rest_v1/page/html/NASDAQ-100",
)
# A list shorter than this is a layout change, not an index (the Nasdaq-100 has
# ~100 members): refuse it rather than wipe the membership flags.
_NASDAQ100_MIN_CONSTITUENTS = 80
# Percent-encoded "&" — the REST API path segment is the page title.
_SP500_PAGE = "List_of_S%26P_500_companies"
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_USER_AGENT = "FinAnalyzer2 research tool admin@finanalyzer2.dev"


# Protocol for the European constituent source (Wikipedia lists in
# production; stubbed in tests). Keeps the seed job decoupled from HTTP.
class EuropeanSource(Protocol):
    """Source of Euro Stoxx 50 / DAX constituent rows."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Return rows with ticker, name, index, currency."""
        ...


class SP500Source(Protocol):
    """Source of S&P 500 constituent rows (membership + GICS sector)."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Return rows with an EDGAR-style ``ticker`` and optional ``sector``."""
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


class WikipediaSP500Source:
    """S&P 500 constituent list from Wikipedia ``List_of_S&P_500_companies``.

    Parses the constituents table (Symbol, Security, GICS Sector, ...) via
    the Wikimedia REST HTML API (free, no auth; declared User-Agent). The
    S&P 500 is the default dashboard universe (design §1 G1), so this list
    drives the ``company.is_sp500`` membership flag.
    """

    name = "wikipedia-sp500"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        """Create the source.

        Args:
            client: Optional HTTP client (tests inject a mock transport).
                Redirects are followed by default (Wikimedia REST API 307s).
        """
        self._client = client or httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        self._client.headers["User-Agent"] = _USER_AGENT

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Fetch and parse the S&P 500 constituents table.

        Returns:
            One row per constituent: ``ticker`` (EDGAR-style, share-class
            dots normalized to dashes, e.g. ``BRK-B``) and GICS ``sector``.

        Raises:
            ProviderError: The page is unreachable or nothing parses.
        """
        try:
            response = await self._client.get(f"{_WIKI_BASE}/{_SP500_PAGE}")
        except httpx.HTTPError as exc:
            raise ProviderError(f"wikipedia: fetch failed for {_SP500_PAGE}: {exc}") from exc
        if response.status_code != 200:
            raise ProviderError(f"wikipedia: HTTP {response.status_code} for {_SP500_PAGE}")
        rows = _parse_sp500(response.text)
        if not rows:
            raise ProviderError("wikipedia: no S&P 500 constituents parsed")
        return rows


class Nasdaq100Source(Protocol):
    """Source of Nasdaq-100 constituent rows (membership)."""

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Return rows with an EDGAR-style ``ticker``."""
        ...


class WikipediaNasdaq100Source:
    """Nasdaq-100 constituent list from the German/Spanish Wikipedia articles.

    Free, no auth, declared User-Agent. Pages are tried in order; one that
    parses to fewer than ``_NASDAQ100_MIN_CONSTITUENTS`` rows is treated as
    unusable (fail closed).
    """

    name = "wikipedia-nasdaq100"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        """Create the source.

        Args:
            client: Optional HTTP client (tests inject a mock transport).
        """
        self._client = client or httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        self._client.headers["User-Agent"] = _USER_AGENT

    async def get_constituents(self) -> list[dict[str, Any]]:
        """Fetch the first page that yields a plausible constituent list.

        Returns:
            One row per constituent with an EDGAR-normalized ``ticker``.

        Raises:
            ProviderError: Every page is unreachable or implausibly short.
        """
        errors: list[str] = []
        for url in _NASDAQ100_PAGES:
            try:
                response = await self._client.get(url)
            except httpx.HTTPError as exc:
                errors.append(f"{url}: {exc}")
                continue
            if response.status_code != 200:
                errors.append(f"{url}: HTTP {response.status_code}")
                continue
            rows = _parse_nasdaq100(response.text)
            if len(rows) >= _NASDAQ100_MIN_CONSTITUENTS:
                return rows
            errors.append(f"{url}: only {len(rows)} constituents parsed")
        raise ProviderError("wikipedia: no usable Nasdaq-100 list (" + "; ".join(errors) + ")")


def _parse_nasdaq100(html: str) -> list[dict[str, Any]]:
    """Parse ticker rows from the table whose first header is "Symbol"/"Símbolo".

    A cell may hold several share classes ("GOOG, GOOGL") and footnote marks
    ("MSFT[1]"); both are normalized to one EDGAR-style ticker per row.
    """
    tables = re.findall(r"<table[^>]*wikitable(.*?)</table>", html, flags=re.DOTALL | re.IGNORECASE)
    constituents: list[dict[str, Any]] = []
    for table in tables:
        table_rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table, flags=re.DOTALL)
        if not table_rows:
            continue
        headers = [
            _cell_text(cell).lower()
            for cell in re.findall(r"<th[^>]*>(.*?)</th>", table_rows[0], flags=re.DOTALL)
        ]
        symbol_col = _find_column(headers, ("symbol", "símbolo", "simbolo", "ticker"))
        if symbol_col is None:
            continue
        for body_row in table_rows[1:]:
            cells = [
                _cell_text(cell)
                for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", body_row, flags=re.DOTALL)
            ]
            if len(cells) <= symbol_col:
                continue
            for raw in re.sub(r"\[[^\]]*\]", "", cells[symbol_col]).split(","):
                symbol = _normalize_us_ticker(raw)
                if re.fullmatch(r"[A-Z][A-Z0-9-]{0,9}", symbol):
                    constituents.append({"ticker": symbol})
    return constituents


def _cell_text(cell_html: str) -> str:
    """Strip tags and decode entities from one table cell."""
    return html_lib.unescape(re.sub(r"<[^>]+>", "", cell_html)).strip()


def _normalize_us_ticker(ticker: str) -> str:
    """Normalize a US ticker to EDGAR form (``BRK.B`` → ``BRK-B``, upper)."""
    return ticker.strip().upper().replace(".", "-")


def _parse_sp500(html: str) -> list[dict[str, Any]]:
    """Parse (ticker, GICS sector) rows from the S&P 500 constituents table.

    Only tables whose header row has both a "Symbol" and a "GICS Sector"
    column are read, so the "selected changes" table is ignored.

    Args:
        html: Wikimedia REST HTML of ``List_of_S&P_500_companies``.

    Returns:
        Rows with EDGAR-normalized ``ticker``, ``sector`` (None if blank) and the
        ISO index-entry date ``added`` (None when the cell is not a date).
    """
    tables = re.findall(r"<table[^>]*wikitable(.*?)</table>", html, flags=re.DOTALL | re.IGNORECASE)
    constituents: list[dict[str, Any]] = []
    for table in tables:
        table_rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table, flags=re.DOTALL)
        if not table_rows:
            continue
        headers = [
            _cell_text(cell).lower()
            for cell in re.findall(r"<th[^>]*>(.*?)</th>", table_rows[0], flags=re.DOTALL)
        ]
        symbol_col = _find_column(headers, ("symbol",))
        sector_col = _find_column(headers, ("gics sector",))
        added_col = _find_column(headers, ("date added",))
        if symbol_col is None or sector_col is None:
            continue
        for body_row in table_rows[1:]:
            cells = [
                _cell_text(cell)
                for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", body_row, flags=re.DOTALL)
            ]
            if len(cells) <= max(symbol_col, sector_col) or not cells[symbol_col]:
                continue
            added = cells[added_col] if added_col is not None and added_col < len(cells) else ""
            constituents.append(
                {
                    "ticker": _normalize_us_ticker(cells[symbol_col]),
                    "sector": cells[sector_col] or None,
                    "added": added[:10] if _ISO_DATE.fullmatch(added[:10]) else None,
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
    sp500: SP500Source | None = None,
    nasdaq100: Nasdaq100Source | None = None,
) -> int:
    """Upsert the full universe and deactivate missing tickers.

    US rows get ``is_sp500`` from the S&P 500 constituent list and their
    GICS sector when the list provides one. If that list is unavailable
    (``ProviderError``) the seed fails closed for membership: existing
    ``is_sp500`` flags are left untouched and new US rows default to
    non-members — never everyone flagged, never everyone cleared.

    Args:
        session: Active async database session.
        edgar: EDGAR provider (defaults to a real :class:`EdgarProvider`).
        european: European constituent source (defaults to Wikipedia).
        sp500: S&P 500 constituent source (defaults to
            :class:`WikipediaSP500Source`).
        nasdaq100: Nasdaq-100 constituent source (defaults to
            :class:`WikipediaNasdaq100Source`); like the S&P 500 list it fails
            closed — an unavailable list leaves ``is_nasdaq100`` untouched.

    Returns:
        The number of active company rows after the seed.

    Raises:
        ProviderError: The EDGAR universe or European lists are unavailable.
    """
    edgar = edgar or EdgarProvider()
    european = european or WikipediaEuropeanSource()
    sp500 = sp500 or WikipediaSP500Source()
    nasdaq100 = nasdaq100 or WikipediaNasdaq100Source()

    us_rows = await edgar.get_universe()
    eu_rows = await european.get_constituents()
    sp500_rows = await _load_sp500(sp500)
    sp500_sectors = None if sp500_rows is None else {t: s for t, (s, _) in sp500_rows.items()}
    sp500_added = {} if sp500_rows is None else {t: a for t, (_, a) in sp500_rows.items() if a}
    nasdaq100_members = await _load_nasdaq100(nasdaq100)

    existing = {row.ticker: row for row in (await session.execute(select(Company))).scalars().all()}

    seen: set[str] = set()
    for row in us_rows:
        ticker = row["ticker"].upper()
        seen.add(ticker)
        us_fields: dict[str, Any] = {
            "name": row["name"],
            "cik": row.get("cik"),
            "exchange": row.get("exchange"),
            "sector": row.get("sector"),
            "currency": row.get("currency", "USD"),
            "active": True,
        }
        if sp500_sectors is not None:
            us_fields["is_sp500"] = ticker in sp500_sectors
            us_fields["sector"] = sp500_sectors.get(ticker) or us_fields["sector"]
        elif ticker not in existing:
            us_fields["is_sp500"] = False
        if nasdaq100_members is not None:
            us_fields["is_nasdaq100"] = ticker in nasdaq100_members
        elif ticker not in existing:
            us_fields["is_nasdaq100"] = False
        _upsert(session, existing, ticker=ticker, fields=us_fields)
        if sp500_sectors is not None:
            # Set directly: a leaver's entry date must be cleared, which _upsert never does.
            existing[ticker].sp500_added = sp500_added.get(ticker)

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


async def _load_sp500(source: SP500Source) -> dict[str, tuple[str | None, date | None]] | None:
    """Load S&P 500 membership as normalized ticker → (GICS sector, entry date).

    Returns:
        The membership map, or ``None`` when the source failed (the caller
        then leaves existing ``is_sp500`` flags untouched).
    """
    try:
        rows = await source.get_constituents()
    except ProviderError as exc:
        logger.warning("sp500_constituents_unavailable", error=str(exc))
        return None
    return {
        _normalize_us_ticker(str(row["ticker"])): (row.get("sector"), _iso_date(row.get("added")))
        for row in rows
    }


def _iso_date(value: Any) -> date | None:
    """An ISO ``YYYY-MM-DD`` string as a date; anything else → None."""
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


async def _load_nasdaq100(source: Nasdaq100Source) -> set[str] | None:
    """Load Nasdaq-100 membership as normalized tickers (``None`` = source failed)."""
    try:
        rows = await source.get_constituents()
    except ProviderError as exc:
        logger.warning("nasdaq100_constituents_unavailable", error=str(exc))
        return None
    return {_normalize_us_ticker(str(row["ticker"])) for row in rows}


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
