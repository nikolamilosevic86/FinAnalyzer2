"""Clean point-in-time history for ML training (features-v2): download, store, load.

Three stores feed the monthly training panel (see :mod:`app.ml.features`):

- ``ml_price_monthly``: monthly price history since 1990 (Yahoo chart, ``interval=1mo``).
- ``split_event``: split events, so as-reported share counts and per-share values
  can be put on each date's share basis.
- ``ml_fundamental``: first-reported annual EDGAR facts with their *original* filing
  date. The statement store keeps the latest restated values and the latest filing
  date, which would leak later knowledge into older rows.

When a ticker has no clean facts (European names, or EDGAR unavailable), loading
falls back to the statement store: concepts are mapped to the same field names, and
the filing date is the stored ``filed_at`` (else period end + 90 days). Such tickers
are marked ``clean_history=False``. They get a score, but they never enter the
training set.

Provider data is untrusted: non-finite or non-positive prices and non-finite facts
are dropped on write.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company, MlFundamental, MlPriceMonthly, PriceDaily, SplitEvent, Statement
from app.ingestion.base import ProviderError
from app.ml.features import Fact, MonthlyBar, TickerData
from app.ml.features import SplitEvent as SplitRecord

logger = get_logger(__name__)

# Conservative publication lag when a fallback statement has no filing date.
_DEFAULT_FILING_LAG_DAYS = 90
_ANNUAL_PERIOD_PREFIX = "FY"
# Statement-store concept → ML field (fallback path; aliases already resolved upstream).
_STATEMENT_FIELDS: dict[str, str] = {
    "Revenues": "revenue",
    "NetIncomeLoss": "net_income",
    "GrossProfit": "gross_profit",
    "OperatingIncomeLoss": "operating_income",
    "NetCashProvidedByUsedInOperatingActivities": "ocf",
    "Assets": "assets",
    "Liabilities": "liabilities",
    "StockholdersEquity": "equity",
    "AssetsCurrent": "assets_current",
    "LiabilitiesCurrent": "liabilities_current",
    "RetainedEarningsAccumulatedDeficit": "retained_earnings",
    "LongTermDebtNoncurrent": "lt_debt",
    "CommonStockSharesOutstanding": "wavg_shares",
}


class MonthlyHistorySource(Protocol):
    """Provider of monthly bars and splits (e.g. :class:`YahooChartProvider`)."""

    async def get_monthly_history(self, ticker: str) -> dict[str, Any]:
        """Monthly bars and split events for ``ticker``."""


class FirstReportedSource(Protocol):
    """Provider of first-reported annual facts (e.g. :class:`EdgarProvider`)."""

    async def get_first_reported_facts(self, ticker: str) -> list[dict[str, Any]]:
        """First-reported facts for ``ticker``."""


def _positive(value: Any) -> float | None:
    """A finite, positive float, else None."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def _finite(value: Any) -> float | None:
    """A finite float, else None."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


async def store_monthly_history(
    session: AsyncSession, ticker: str, history: dict[str, Any], *, today: date | None = None
) -> int:
    """Replace ``ticker``'s monthly bars and split events (not committed).

    Args:
        session: Async session.
        ticker: Company ticker.
        history: :meth:`YahooChartProvider.get_monthly_history` output.
        today: The download date (default: today, UTC). The running month's bar is
            priced mid-month, so it is not stored; daily prices cover that month until
            the next download.

    Returns:
        Bars stored. Bars with a non-positive or non-finite close are dropped.
    """
    running_month = (today or datetime.now(UTC).date()).replace(day=1)
    await session.execute(delete(MlPriceMonthly).where(MlPriceMonthly.ticker == ticker))
    await session.execute(delete(SplitEvent).where(SplitEvent.ticker == ticker))
    stored = 0
    for bar in history.get("bars") or []:
        close, adj = _positive(bar.get("close")), _positive(bar.get("adj_close"))
        month = bar.get("month")
        if close is None or adj is None or not isinstance(month, date) or month >= running_month:
            continue
        dividend = _finite(bar.get("dividend"))
        session.add(
            MlPriceMonthly(
                ticker=ticker,
                month=month,
                close=close,
                adj_close=adj,
                high=_positive(bar.get("high")),
                dividend=dividend if dividend is not None and dividend >= 0 else 0.0,
            )
        )
        stored += 1
    for split in history.get("splits") or []:
        ratio, day = _positive(split.get("ratio")), split.get("date")
        if ratio is not None and isinstance(day, date):
            session.add(SplitEvent(ticker=ticker, date=day, ratio=ratio))
    return stored


async def store_first_reported_facts(
    session: AsyncSession, ticker: str, facts: Iterable[dict[str, Any]]
) -> int:
    """Replace ``ticker``'s first-reported facts (not committed).

    Returns:
        Facts stored (non-finite values and malformed rows are dropped).
    """
    await session.execute(delete(MlFundamental).where(MlFundamental.ticker == ticker))
    seen: set[tuple[str, date]] = set()
    stored = 0
    for fact in facts:
        value = _finite(fact.get("value"))
        concept, end, filed = fact.get("concept"), fact.get("period_end"), fact.get("filed_on")
        if value is None or not isinstance(concept, str):
            continue
        if not isinstance(end, date) or not isinstance(filed, date) or (concept, end) in seen:
            continue
        seen.add((concept, end))
        session.add(
            MlFundamental(
                ticker=ticker, concept=concept, period_end=end, value=value, filed_on=filed
            )
        )
        stored += 1
    return stored


async def stale_history_tickers(
    session: AsyncSession, tickers: list[str], *, today: date | None = None
) -> list[str]:
    """Tickers whose monthly history is missing or ends before last month.

    Such histories miss the latest completed months and any split since the download
    (daily prices fill the gap, but on the post-split basis), so they are downloaded
    again.

    Args:
        session: Async session.
        tickers: Candidate tickers.
        today: Reference date (default: today, UTC).

    Returns:
        The stale tickers, in the order given.
    """
    current = (today or datetime.now(UTC).date()).replace(day=1)
    last_month = (current - timedelta(days=1)).replace(day=1)
    rows = await session.execute(
        select(MlPriceMonthly.ticker, func.max(MlPriceMonthly.month))
        .where(MlPriceMonthly.ticker.in_(tickers))
        .group_by(MlPriceMonthly.ticker)
    )
    newest = dict(rows.all())
    return [t for t in tickers if newest.get(t) is None or newest[t] < last_month]


async def sync_ml_history(
    session: AsyncSession,
    tickers: list[str],
    *,
    chart: MonthlyHistorySource,
    edgar: FirstReportedSource,
    eu_tickers: set[str],
) -> dict[str, int]:
    """Download and store monthly prices, splits and (for US names) first-reported facts.

    Each ticker is fetched and written on its own, so one failure never loses the
    batch. The session is committed once at the end.

    Returns:
        ``prices`` (tickers with monthly history stored), ``facts`` (tickers with
        facts stored) and ``failed`` (tickers where every download failed).
    """
    prices = facts = failed = 0
    for ticker in tickers:
        ok = False
        try:
            if await store_monthly_history(
                session, ticker, await chart.get_monthly_history(ticker)
            ):
                prices += 1
                ok = True
        except ProviderError as exc:
            logger.warning("ml_history_prices_failed", ticker=ticker, error=str(exc))
        if ticker not in eu_tickers:
            try:
                rows = await edgar.get_first_reported_facts(ticker)
                if await store_first_reported_facts(session, ticker, rows):
                    facts += 1
                    ok = True
            except ProviderError as exc:
                logger.warning("ml_history_facts_failed", ticker=ticker, error=str(exc))
        failed += 0 if ok else 1
    await session.commit()
    return {"prices": prices, "facts": facts, "failed": failed}


async def _monthly_bars(
    session: AsyncSession, tickers: list[str]
) -> dict[str, dict[date, MonthlyBar]]:
    rows = await session.execute(
        select(
            MlPriceMonthly.ticker,
            MlPriceMonthly.month,
            MlPriceMonthly.close,
            MlPriceMonthly.adj_close,
            MlPriceMonthly.high,
            MlPriceMonthly.dividend,
        ).where(MlPriceMonthly.ticker.in_(tickers))
    )
    bars: dict[str, dict[date, MonthlyBar]] = defaultdict(dict)
    for ticker, month, close, adj, high, dividend in rows:
        bars[ticker][month] = MonthlyBar(
            month=month,
            close=float(close),
            adj_close=float(adj),
            high=None if high is None else float(high),
            dividend=float(dividend or 0),
        )
    return bars


async def _extend_with_daily(
    session: AsyncSession, tickers: list[str], bars: dict[str, dict[date, MonthlyBar]]
) -> None:
    """Add months missing from the monthly history using daily prices (latest bar wins).

    Daily bars never override a stored monthly bar. Their dividend is unknown (None),
    so the trailing dividend yield of such a row is N/A rather than wrong.
    """
    rows = await session.execute(
        select(
            PriceDaily.ticker,
            PriceDaily.date,
            PriceDaily.close,
            PriceDaily.adj_close,
            PriceDaily.high,
        )
        .where(PriceDaily.ticker.in_(tickers))
        .order_by(PriceDaily.ticker, PriceDaily.date)
    )
    daily: dict[tuple[str, date], tuple[float, float]] = {}
    highs: dict[tuple[str, date], float] = {}
    for ticker, day, close, adj, high in rows:
        close_value = _positive(close)
        adj_value = _positive(adj) or close_value
        if close_value is None or adj_value is None:
            continue
        key = (ticker, day.replace(day=1))
        daily[key] = (close_value, adj_value)
        if (h := _positive(high)) is not None:
            highs[key] = max(highs.get(key, 0.0), h)
    for (ticker, month), (close_value, adj_value) in daily.items():
        series = bars[ticker]
        if month in series:
            continue
        monthly = [b for b in series.values() if b.dividend is not None]
        if monthly:
            # Monthly adjusted closes are relative to that download's date; continue the
            # newest one's dividend factor (no new dividends assumed since).
            anchor = max(monthly, key=lambda b: b.month)
            adj_value = close_value * anchor.adj_close / anchor.close
        series[month] = MonthlyBar(
            month=month,
            close=close_value,
            adj_close=adj_value,
            high=highs.get((ticker, month)),
            dividend=None,
        )


async def _clean_facts(session: AsyncSession, tickers: list[str]) -> dict[str, list[Fact]]:
    rows = await session.execute(
        select(
            MlFundamental.ticker,
            MlFundamental.concept,
            MlFundamental.period_end,
            MlFundamental.value,
            MlFundamental.filed_on,
        ).where(MlFundamental.ticker.in_(tickers))
    )
    facts: dict[str, list[Fact]] = defaultdict(list)
    for ticker, concept, end, value, filed in rows:
        number = _finite(value)
        if number is not None:
            facts[ticker].append(Fact(concept, end, number, filed))
    return facts


async def _fallback_facts(session: AsyncSession, tickers: list[str]) -> dict[str, list[Fact]]:
    """Facts from the (restated) statement store, mapped to ML field names."""
    rows = await session.execute(
        select(
            Statement.ticker,
            Statement.period_end,
            Statement.filed_at,
            Statement.json_payload,
        ).where(Statement.ticker.in_(tickers), Statement.period.like(f"{_ANNUAL_PERIOD_PREFIX}%"))
    )
    merged: dict[tuple[str, str, date], Fact] = {}
    for ticker, end, filed_at, payload in rows:
        values = (payload or {}).get("values")
        if not isinstance(values, dict):
            continue
        filed = (
            filed_at.date()
            if filed_at is not None
            else end + timedelta(days=_DEFAULT_FILING_LAG_DAYS)
        )
        for concept, field in _STATEMENT_FIELDS.items():
            number = _finite(values.get(concept))
            if number is not None:
                merged[(ticker, field, end)] = Fact(field, end, number, filed)
    facts: dict[str, list[Fact]] = defaultdict(list)
    for (ticker, _, _), fact in merged.items():
        facts[ticker].append(fact)
    return facts


async def load_ticker_data(session: AsyncSession, tickers: list[str]) -> list[TickerData]:
    """Load the panel inputs for ``tickers`` (only tickers with any price history).

    Returns:
        One :class:`TickerData` per ticker that has bars, in ticker order.
    """
    if not tickers:
        return []
    bars = await _monthly_bars(session, tickers)
    await _extend_with_daily(session, tickers, bars)
    splits: dict[str, list[SplitRecord]] = defaultdict(list)
    for ticker, day, ratio in await session.execute(
        select(SplitEvent.ticker, SplitEvent.date, SplitEvent.ratio).where(
            SplitEvent.ticker.in_(tickers)
        )
    ):
        if (value := _positive(ratio)) is not None:
            splits[ticker].append(SplitRecord(day, value))
    clean = await _clean_facts(session, tickers)
    fallback = await _fallback_facts(session, [t for t in tickers if t not in clean])
    added = dict(
        (
            await session.execute(
                select(Company.ticker, Company.sp500_added).where(Company.ticker.in_(tickers))
            )
        ).all()
    )
    result: list[TickerData] = []
    for ticker in sorted(tickers):
        if not bars.get(ticker):
            continue
        is_clean = ticker in clean
        result.append(
            TickerData(
                ticker=ticker,
                bars=[bars[ticker][m] for m in sorted(bars[ticker])],
                splits=sorted(splits.get(ticker, []), key=lambda s: s.date),
                facts=clean[ticker] if is_clean else fallback.get(ticker, []),
                sp500_added=added.get(ticker),
                clean_history=is_clean,
            )
        )
    return result
