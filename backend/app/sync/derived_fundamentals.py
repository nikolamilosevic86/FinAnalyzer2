"""Derived fundamentals snapshots from data already in the database.

When Yahoo's quote endpoint is unavailable (rate-limited), the fundamentals
snapshot is rebuilt from the latest stored close (``price_daily``) and the
latest annual statement period (``statement``, EDGAR for US names), plus an
optional trailing-twelve-month dividend sum from a dividends provider.

Rules (design §4.3 data-gap rules — never fabricate):

- A metric is omitted when it can't be computed meaningfully (EPS ≤ 0 → no
  P/E; equity ≤ 0 → no P/B / book value; missing revenue → no P/S).
- All inputs are validated as finite numbers before use (statement payloads
  originate from untrusted provider data, working agreement §2).
- Snapshots are written for today with source ``"derived"``; a provider
  snapshot (e.g. ``yfinance``) for today is authoritative and never
  overwritten.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company, FundamentalsSnapshot, PriceDaily, Statement
from app.ingestion.base import ProviderError
from app.ingestion.yahoo_chart import YahooChartProvider

logger = get_logger(__name__)

DERIVED_SOURCE = "derived"
COMMIT_BATCH_SIZE = 50
DIVIDEND_TTM_DAYS = 365
# Statement source precedence (EDGAR is authoritative for US names).
_PREFERRED_STATEMENT_SOURCE = "edgar"
_ANNUAL_PERIOD_PREFIX = "FY"
_REVENUE_CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
_EPS_CONCEPT = "EarningsPerShareDiluted"
_SHARES_CONCEPT = "CommonStockSharesOutstanding"
_EQUITY_CONCEPT = "StockholdersEquity"


class DividendsProvider(Protocol):
    """Provider exposing ``get_dividends`` (e.g. :class:`YahooChartProvider`)."""

    async def get_dividends(self, ticker: str) -> list[dict[str, Any]]:
        """Return ``[{"date": ISO date, "amount": Decimal}]`` for ``ticker``."""
        ...


@dataclass
class DerivedResult:
    """Outcome of one derive run.

    Attributes:
        succeeded: Tickers whose derived snapshot was written/refreshed.
        failed: Ticker → reason (no company row, no price, ...).
        skipped: Tickers left alone because a provider snapshot exists today.
    """

    succeeded: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


def _finite(value: Any) -> float | None:
    """A finite real number as float; bools, strings, NaN and ±inf are not amounts."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


async def _latest_close(session: AsyncSession, ticker: str) -> float | None:
    """The latest raw close (not adj_close: ratios use today's market price)."""
    close = (
        await session.execute(
            select(PriceDaily.close)
            .where(PriceDaily.ticker == ticker)
            .order_by(PriceDaily.date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return _finite(close)


def _latest_annual_values(rows: Iterable[Statement]) -> tuple[str | None, dict[str, float]]:
    """Merge the newest annual period's statement rows into one concept map.

    Returns:
        ``(period, {concept: finite value})``; ``(None, {})`` when no annual
        statement exists.
    """
    annual = [row for row in rows if row.period.startswith(_ANNUAL_PERIOD_PREFIX)]
    if not annual:
        return None, {}
    sources = {row.source for row in annual}
    source = _PREFERRED_STATEMENT_SOURCE if _PREFERRED_STATEMENT_SOURCE in sources else None
    candidates = [row for row in annual if source is None or row.source == source]
    latest = max(candidates, key=lambda row: (row.period_end, row.period))
    values: dict[str, float] = {}
    for row in candidates:
        if row.period != latest.period or row.source != latest.source:
            continue
        raw = (row.json_payload or {}).get("values")
        if not isinstance(raw, dict):
            continue
        for concept, amount in raw.items():
            number = _finite(amount)
            if number is not None:
                values[str(concept)] = number
    return latest.period, values


def _positive_ratio(numerator: float | None, denominator: float | None) -> float | None:
    """``numerator / denominator`` when both exist and the denominator is > 0."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    ratio = numerator / denominator
    return ratio if math.isfinite(ratio) else None


def _valuation_metrics(price: float, values: dict[str, float]) -> dict[str, float]:
    """Valuation multiples from a close and one annual statement period.

    Args:
        price: Latest close, listing currency per share.
        values: Concept → amount for the latest annual period (reporting currency).

    Returns:
        A subset of ``eps_ttm`` (per share), ``pe_ratio``, ``market_cap``
        (currency units), ``ps_ratio``, ``pb_ratio`` (multiples) and
        ``book_value`` (equity per share). Uncomputable metrics are omitted.
    """
    metrics: dict[str, float] = {}
    eps = values.get(_EPS_CONCEPT)
    shares = values.get(_SHARES_CONCEPT)
    equity = values.get(_EQUITY_CONCEPT)
    revenue = next((values[c] for c in _REVENUE_CONCEPTS if c in values), None)
    if eps is not None:
        metrics["eps_ttm"] = eps
        if (pe := _positive_ratio(price, eps)) is not None:
            metrics["pe_ratio"] = pe
    if shares is None or shares <= 0:
        return metrics
    market_cap = price * shares
    if not math.isfinite(market_cap):
        return metrics
    metrics["market_cap"] = market_cap
    if (ps := _positive_ratio(market_cap, revenue)) is not None:
        metrics["ps_ratio"] = ps
    if equity is not None and equity > 0:
        if (pb := _positive_ratio(market_cap, equity)) is not None:
            metrics["pb_ratio"] = pb
        if (book := _positive_ratio(equity, shares)) is not None:
            metrics["book_value"] = book
    return metrics


def _ttm_dividends(rows: list[dict[str, Any]], today: date) -> float:
    """Sum of per-share dividends paid in the trailing twelve months.

    Raises:
        ProviderError: A row has an unparseable date or a non-finite/negative amount.
    """
    since = today - timedelta(days=DIVIDEND_TTM_DAYS)
    total = 0.0
    for row in rows:
        try:
            paid_on = date.fromisoformat(str(row.get("date")))
        except ValueError as exc:
            raise ProviderError("dividend row has an invalid date") from exc
        amount = _finite(row.get("amount"))
        if amount is None or amount < 0:
            raise ProviderError("dividend row has an invalid amount")
        if since < paid_on <= today:
            total += amount
    return total


async def _dividend_yield(
    provider: DividendsProvider, ticker: str, price: float, today: date
) -> float | None:
    """TTM dividend yield (decimal fraction), or None when the provider fails."""
    try:
        rows = await provider.get_dividends(ticker)
        return _ttm_dividends(rows, today) / price
    except ProviderError as exc:
        logger.warning("derived_dividends_unavailable", ticker=ticker, error=str(exc))
        return None


async def _derive_one(
    session: AsyncSession,
    company: Company,
    today: date,
    dividends_provider: DividendsProvider | None,
    result: DerivedResult,
) -> None:
    """Derive and upsert one ticker's snapshot, recording the outcome."""
    ticker = company.ticker
    existing = (
        await session.execute(
            select(FundamentalsSnapshot).where(
                FundamentalsSnapshot.ticker == ticker, FundamentalsSnapshot.as_of == today
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.source != DERIVED_SOURCE:
        result.skipped.append(ticker)
        return
    price = await _latest_close(session, ticker)
    if price is None or price <= 0:
        result.failed[ticker] = "no price data synced yet"
        return

    statements = (
        (await session.execute(select(Statement).where(Statement.ticker == ticker))).scalars().all()
    )
    period, values = _latest_annual_values(statements)
    payload: dict[str, Any] = {
        "ticker": ticker,
        "currency": company.currency,
        "sector": company.sector,
        "source": DERIVED_SOURCE,
        "price": price,
        "statement_period": period,
        **_valuation_metrics(price, values),
    }
    if dividends_provider is not None:
        dividend_yield = await _dividend_yield(dividends_provider, ticker, price, today)
        if dividend_yield is not None and math.isfinite(dividend_yield):
            payload["dividend_yield"] = dividend_yield

    if existing is None:
        session.add(
            FundamentalsSnapshot(
                ticker=ticker, as_of=today, json_payload=payload, source=DERIVED_SOURCE
            )
        )
    else:
        existing.json_payload = payload
    result.succeeded.append(ticker)


async def derive_fundamentals(
    session: AsyncSession,
    tickers: list[str],
    *,
    dividends_provider: Any | None = None,
) -> DerivedResult:
    """Build today's fundamentals snapshots from stored prices and statements.

    Args:
        session: Active async database session.
        tickers: Tickers to derive.
        dividends_provider: Optional object with ``async get_dividends(ticker)``
            (see :class:`DividendsProvider`); when given, ``dividend_yield``
            (TTM dividends / price, decimal fraction) is added. Provider
            errors drop the field for that ticker only.

    Returns:
        A :class:`DerivedResult`; tickers without a company row or a price
        are recorded as failed, tickers with a provider snapshot today as
        skipped. Commits every :data:`COMMIT_BATCH_SIZE` tickers.
    """
    result = DerivedResult()
    today = date.today()
    for index, ticker in enumerate(tickers, start=1):
        company = await session.get(Company, ticker)
        if company is None:
            result.failed[ticker] = "unknown ticker (no company row)"
        else:
            await _derive_one(session, company, today, dividends_provider, result)
        if index % COMMIT_BATCH_SIZE == 0:
            await session.commit()
    await session.commit()
    logger.info(
        "derived_fundamentals_done",
        succeeded=len(result.succeeded),
        failed=len(result.failed),
        skipped=len(result.skipped),
    )
    return result


async def derived_fundamentals_job(session: AsyncSession) -> dict[str, Any]:
    """Derive fundamentals for every active company (Yahoo chart dividends).

    Args:
        session: Active async database session.

    Returns:
        ``{"succeeded": n, "failed": m, "skipped": k}`` ticker counts.
    """
    tickers = list(
        (await session.execute(select(Company.ticker).where(Company.active.is_(True)))).scalars()
    )
    result = await derive_fundamentals(session, tickers, dividends_provider=YahooChartProvider())
    return {
        "succeeded": len(result.succeeded),
        "failed": len(result.failed),
        "skipped": len(result.skipped),
    }
