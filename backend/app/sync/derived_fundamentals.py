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
from app.ingestion.yahoo_quote import YahooQuoteProvider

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
_NET_INCOME_CONCEPT = "NetIncomeLoss"
# Balance-sheet quantities that may be carried from a recent older period.
_CARRY_FORWARD_CONCEPTS = (_SHARES_CONCEPT, _EQUITY_CONCEPT)
_CARRY_FORWARD_PERIODS = 2


class DividendsProvider(Protocol):
    """Provider exposing ``get_dividends`` (e.g. :class:`YahooChartProvider`)."""

    async def get_dividends(self, ticker: str) -> list[dict[str, Any]]:
        """Return ``[{"date": ISO date, "amount": Decimal}]`` for ``ticker``."""
        ...


class QuotesProvider(Protocol):
    """Provider exposing ``get_quote`` (e.g. :class:`YahooQuoteProvider`)."""

    async def get_quote(self, ticker: str) -> dict[str, Any]:
        """Return quote-level valuation fields (``market_cap``, ``trailing_pe``, …)."""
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


def _annual_values_by_period(rows: Iterable[Statement]) -> list[tuple[str, dict[str, float]]]:
    """Per annual period (newest first) the merged concept map across sources.

    Within one period the preferred source wins per concept; other sources only
    fill the gaps (e.g. EDGAR lacks a share count that Yahoo reports).
    """
    grouped: dict[tuple[date, str], list[Statement]] = {}
    for row in rows:
        if row.period.startswith(_ANNUAL_PERIOD_PREFIX):
            grouped.setdefault((row.period_end, row.period), []).append(row)
    periods: list[tuple[str, dict[str, float]]] = []
    for (_, period), group in sorted(grouped.items(), reverse=True):
        values: dict[str, float] = {}
        for row in sorted(group, key=lambda r: r.source != _PREFERRED_STATEMENT_SOURCE):
            raw = (row.json_payload or {}).get("values")
            if not isinstance(raw, dict):
                continue
            for concept, amount in raw.items():
                number = _finite(amount)
                if number is not None:
                    values.setdefault(str(concept), number)
        periods.append((period, values))
    return periods


def _latest_annual_values(rows: Iterable[Statement]) -> tuple[str | None, dict[str, float]]:
    """The newest annual period's concept map, with stock-type gap filling.

    Flow concepts (EPS, revenue, net income) come only from the newest period so
    a stale figure is never presented as current. Balance-sheet counts
    (:data:`_CARRY_FORWARD_CONCEPTS`) may come from up to
    :data:`_CARRY_FORWARD_PERIODS` older periods when the newest lacks them.

    Returns:
        ``(period, {concept: finite value})``; ``(None, {})`` when no annual
        statement exists.
    """
    periods = _annual_values_by_period(rows)
    if not periods:
        return None, {}
    period, values = periods[0]
    values = dict(values)
    for _, older in periods[1 : 1 + _CARRY_FORWARD_PERIODS]:
        for concept in _CARRY_FORWARD_CONCEPTS:
            if concept not in values and concept in older:
                values[concept] = older[concept]
    return period, values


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
    shares = values.get(_SHARES_CONCEPT)
    eps = values.get(_EPS_CONCEPT)
    net_income = values.get(_NET_INCOME_CONCEPT)
    if eps is None and net_income is not None and shares is not None and shares > 0:
        eps = net_income / shares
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


def _positive(value: Any) -> float | None:
    """A finite strictly-positive number, else None."""
    number = _finite(value)
    return number if number is not None and number > 0 else None


def _apply_quote(
    metrics: dict[str, float], quote: dict[str, Any], values: dict[str, float]
) -> None:
    """Fill multiples the statements could not give from a Yahoo quote (never overwrite).

    Statement-derived figures stay authoritative; the quote only closes gaps
    (typically names whose filings lack share counts or EPS). Non-positive
    multiples are dropped as meaningless.
    """
    for key, quote_key in (
        ("pe_ratio", "trailing_pe"),
        ("market_cap", "market_cap"),
        ("pb_ratio", "price_to_book"),
        ("book_value", "book_value"),
        ("forward_pe", "forward_pe"),
    ):
        if key not in metrics and (number := _positive(quote.get(quote_key))) is not None:
            metrics[key] = number
    if "eps_ttm" not in metrics and (eps := _finite(quote.get("trailing_eps"))) is not None:
        metrics["eps_ttm"] = eps
    revenue = next((values[c] for c in _REVENUE_CONCEPTS if c in values), None)
    ps = _positive_ratio(metrics.get("market_cap"), revenue)
    if "ps_ratio" not in metrics and ps is not None:
        metrics["ps_ratio"] = ps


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
    quotes_provider: QuotesProvider | None,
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
    metrics = _valuation_metrics(price, values)
    if quotes_provider is not None:
        try:
            _apply_quote(metrics, await quotes_provider.get_quote(ticker), values)
        except ProviderError as exc:
            logger.info("derived_quote_unavailable", ticker=ticker, error=str(exc))
    payload: dict[str, Any] = {
        "ticker": ticker,
        "currency": company.currency,
        "sector": company.sector,
        "source": DERIVED_SOURCE,
        "price": price,
        "statement_period": period,
        **metrics,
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
    quotes_provider: Any | None = None,
) -> DerivedResult:
    """Build today's fundamentals snapshots from stored prices and statements.

    Args:
        session: Active async database session.
        tickers: Tickers to derive.
        dividends_provider: Optional object with ``async get_dividends(ticker)``
            (see :class:`DividendsProvider`); when given, ``dividend_yield``
            (TTM dividends / price, decimal fraction) is added. Provider
            errors drop the field for that ticker only.
        quotes_provider: Optional object with ``async get_quote(ticker)`` (see
            :class:`QuotesProvider`); fills multiples the statements could not
            give (market cap, P/E, P/B, forward P/E). Errors are ignored.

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
            await _derive_one(session, company, today, dividends_provider, quotes_provider, result)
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
    """Derive fundamentals for the analysis scope (core by default; Yahoo chart dividends).

    Args:
        session: Active async database session.

    Returns:
        ``{"succeeded": n, "failed": m, "skipped": k}`` ticker counts.
    """
    from app.universe import load_scope, scope_tickers

    tickers = await scope_tickers(session, await load_scope(session))
    result = await derive_fundamentals(
        session,
        tickers,
        dividends_provider=YahooChartProvider(),
        quotes_provider=YahooQuoteProvider(),
    )
    return {
        "succeeded": len(result.succeeded),
        "failed": len(result.failed),
        "skipped": len(result.skipped),
    }
