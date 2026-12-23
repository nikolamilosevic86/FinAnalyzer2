"""Company financial statements endpoint (design §4.3 section 2, §7.2).

``GET /api/v1/company/{ticker}/financials`` — up to five fiscal periods of
key statement lines (SEC EDGAR for US names), newest first. The income,
balance and cash-flow rows of one period are merged into one entry, and
simple ratios (margins, ROE) are derived. Missing lines are ``null`` —
never 0 (§4.3 data-gap rules); unknown tickers → 404 (generic message).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.company import _require_company
from app.api.deps import get_db_session
from app.db.models import Statement

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)

MAX_PERIODS = 5
# Preferred statement source when a ticker has rows from several sources.
_PREFERRED_SOURCE = "edgar"
_NO_STATEMENTS_REASON = "no statements synced yet"
# XBRL revenue concepts in precedence order (ASC 606 filers often omit Revenues).
_REVENUE_CONCEPTS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")
# Response field → XBRL concept.
_LINE_CONCEPTS = {
    "gross_profit": "GrossProfit",
    "operating_income": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
    "eps_diluted": "EarningsPerShareDiluted",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
    "total_assets": "Assets",
    "total_liabilities": "Liabilities",
    "stockholders_equity": "StockholdersEquity",
    "shares_outstanding": "CommonStockSharesOutstanding",
}


class FinancialPeriod(BaseModel):
    """One fiscal period's key statement lines (reporting currency)."""

    period: str = Field(description="Fiscal period label, e.g. 'FY2026'")
    period_end: str = Field(description="Period end date (ISO)")
    filed_at: str | None = Field(default=None, description="Latest filing timestamp (ISO)")
    revenue: float | None = Field(default=None, description="Total revenue")
    gross_profit: float | None = Field(default=None, description="Gross profit")
    operating_income: float | None = Field(default=None, description="Operating income (loss)")
    net_income: float | None = Field(default=None, description="Net income (loss)")
    eps_diluted: float | None = Field(default=None, description="Diluted EPS (per share)")
    operating_cash_flow: float | None = Field(
        default=None, description="Net cash from operating activities"
    )
    total_assets: float | None = Field(default=None, description="Total assets")
    total_liabilities: float | None = Field(default=None, description="Total liabilities")
    stockholders_equity: float | None = Field(default=None, description="Stockholders' equity")
    shares_outstanding: float | None = Field(
        default=None, description="Common shares outstanding (count)"
    )
    gross_margin: float | None = Field(
        default=None, description="Gross profit / revenue (decimal); null when revenue ≤ 0"
    )
    operating_margin: float | None = Field(
        default=None, description="Operating income / revenue (decimal); null when revenue ≤ 0"
    )
    net_margin: float | None = Field(
        default=None, description="Net income / revenue (decimal); null when revenue ≤ 0"
    )
    roe: float | None = Field(
        default=None,
        description="Return on equity: net income / equity (decimal); null when equity ≤ 0",
    )


class FinancialsResponse(BaseModel):
    """Response of ``GET /company/{ticker}/financials``."""

    ticker: str = Field(description="The requested ticker")
    currency: str = Field(description="Reporting currency of all amounts (§5.1.5)")
    source: str | None = Field(default=None, description="Statement source, e.g. 'edgar'")
    periods: list[FinancialPeriod] = Field(description="Fiscal periods, newest first (max 5)")
    reason: str | None = Field(default=None, description="Why no periods are available")


@dataclass
class _MergedPeriod:
    """All statement rows of one fiscal period, merged."""

    period: str
    period_end: date
    filed_at: datetime | None = None
    values: dict[str, float] = field(default_factory=dict)


def _number(value: Any) -> float | None:
    """A real number as float; bools/strings/None are not amounts."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    """``numerator / denominator`` when both exist and the denominator is > 0."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def _iso_utc(moment: datetime | None) -> str | None:
    """ISO timestamp; naive values (SQLite round-trips) are taken as UTC."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.isoformat()


def _pick_source(rows: Iterable[Statement]) -> str | None:
    """EDGAR when present, else the first source seen (no cross-source mixing)."""
    sources = [row.source for row in rows]
    if not sources:
        return None
    return _PREFERRED_SOURCE if _PREFERRED_SOURCE in sources else sources[0]


def _merge(rows: Iterable[Statement]) -> list[_MergedPeriod]:
    """Merge per-stmt_type rows by period; newest period end first."""
    merged: dict[str, _MergedPeriod] = {}
    for row in rows:
        entry = merged.setdefault(row.period, _MergedPeriod(row.period, row.period_end))
        entry.period_end = max(entry.period_end, row.period_end)
        if row.filed_at is not None and (entry.filed_at is None or row.filed_at > entry.filed_at):
            entry.filed_at = row.filed_at
        values = (row.json_payload or {}).get("values")
        if isinstance(values, dict):
            for concept, raw in values.items():
                amount = _number(raw)
                if amount is not None:
                    entry.values[str(concept)] = amount
    return sorted(merged.values(), key=lambda p: (p.period_end, p.period), reverse=True)


def _to_period(entry: _MergedPeriod) -> FinancialPeriod:
    """Map a merged period to the response shape with derived ratios."""
    values = entry.values
    revenue = next((values[c] for c in _REVENUE_CONCEPTS if c in values), None)
    lines = {name: values.get(concept) for name, concept in _LINE_CONCEPTS.items()}
    return FinancialPeriod(
        period=entry.period,
        period_end=entry.period_end.isoformat(),
        filed_at=_iso_utc(entry.filed_at),
        revenue=revenue,
        **lines,
        gross_margin=_ratio(lines["gross_profit"], revenue),
        operating_margin=_ratio(lines["operating_income"], revenue),
        net_margin=_ratio(lines["net_income"], revenue),
        roe=_ratio(lines["net_income"], lines["stockholders_equity"]),
    )


@router.get("/company/{ticker}/financials", response_model=FinancialsResponse)
async def company_financials(
    ticker: str, session: AsyncSession = _DB_SESSION
) -> FinancialsResponse:
    """Up to five fiscal periods of key statement lines plus margins and ROE."""
    ticker = ticker.upper()
    company = await _require_company(session, ticker)
    rows = list(
        (await session.execute(select(Statement).where(Statement.ticker == ticker))).scalars()
    )
    source = _pick_source(rows)
    periods = _merge(row for row in rows if row.source == source)[:MAX_PERIODS]
    return FinancialsResponse(
        ticker=ticker,
        currency=company.currency,
        source=source,
        periods=[_to_period(entry) for entry in periods],
        reason=None if periods else _NO_STATEMENTS_REASON,
    )
