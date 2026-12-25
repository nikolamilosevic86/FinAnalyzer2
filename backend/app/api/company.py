"""Company profile + fundamentals endpoint (P5.1, design §7.2).

``GET /api/v1/company/{ticker}`` — profile, price metadata (latest close,
52-week band), and the latest fundamentals snapshot with a **sector-median
comparison** per metric (design §4.3.3: every number is shown against its
peer group). Unknown or inactive tickers → 404 with a generic message
(no internals leaked); missing metrics are N/A with a reason — never 0
(§4.3 data-gap rules).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.db.models import Company, FundamentalsSnapshot, PriceDaily

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)

# Metrics surfaced in the fundamentals grid (design §4.3 section 2).
_DAYS_PER_YEAR = 365
_METRICS = ("pe_ratio", "forward_pe", "pb_ratio", "ps_ratio", "market_cap", "dividend_yield")


class CompanyProfile(BaseModel):
    """Static company identity (design §4.3 section 1)."""

    ticker: str = Field(description="Ticker symbol")
    name: str = Field(description="Company name")
    exchange: str | None = Field(default=None, description="Exchange")
    sector: str | None = Field(default=None, description="Sector")
    industry: str | None = Field(default=None, description="Industry")
    currency: str = Field(description="Reporting currency (§5.1.5)")
    is_sp500: bool = Field(description="S&P 500 member")
    is_eurostoxx50: bool = Field(description="Euro Stoxx 50 member")
    is_dax: bool = Field(description="DAX member")


class PriceMeta(BaseModel):
    """Latest price metadata for the page header."""

    close: float | None = Field(default=None, description="Latest close")
    as_of: str | None = Field(default=None, description="Latest bar date (ISO)")
    week_52_high: float | None = Field(default=None, description="52-week high")
    week_52_low: float | None = Field(default=None, description="52-week low")
    reason: str | None = Field(
        default=None, description="Why the price is N/A (§4.3 data-gap rules)"
    )


class MetricComparison(BaseModel):
    """One fundamentals metric vs its sector median (§4.3.3)."""

    metric: str = Field(description="Metric name")
    value: float | None = Field(default=None, description="This company's value")
    sector_median: float | None = Field(default=None, description="Sector median")
    delta: float | None = Field(default=None, description="value − sector_median (same units)")
    delta_pct: float | None = Field(
        default=None, description="(value − median) / median; None when median ≤ 0"
    )
    reason: str | None = Field(default=None, description="Why the value or comparison is N/A")


class CompanyResponse(BaseModel):
    """Response of ``GET /company/{ticker}``."""

    profile: CompanyProfile = Field(description="Company identity")
    price: PriceMeta = Field(description="Latest price metadata")
    fundamentals_as_of: str | None = Field(
        default=None, description="Fundamentals snapshot date (ISO)"
    )
    fundamentals: list[MetricComparison] = Field(
        description="Metrics with sector-median comparison"
    )


async def _require_company(session: AsyncSession, ticker: str) -> Company:
    """The active company row, or 404 with a generic message."""
    company = await session.get(Company, ticker)
    if company is None or not company.active:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


async def _price_meta(session: AsyncSession, ticker: str) -> PriceMeta:
    """Latest close + 52-week band, or N/A with a reason."""
    latest = (
        await session.execute(
            select(PriceDaily)
            .where(PriceDaily.ticker == ticker)
            .order_by(PriceDaily.date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest is None:
        return PriceMeta(reason="no price data synced yet")

    year_ago = latest.date - timedelta(days=_DAYS_PER_YEAR)
    band = (
        await session.execute(
            select(func.max(PriceDaily.high), func.min(PriceDaily.low)).where(
                PriceDaily.ticker == ticker, PriceDaily.date >= year_ago
            )
        )
    ).one()
    high, low = band[0], band[1]
    return PriceMeta(
        close=float(latest.close),
        as_of=latest.date.isoformat(),
        week_52_high=float(high) if high is not None else None,
        week_52_low=float(low) if low is not None else None,
    )


def _median(values: list[float]) -> float | None:
    """The median of a non-empty list; None otherwise."""
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


async def _sector_medians(
    session: AsyncSession, sector: str | None, as_of: date
) -> dict[str, float]:
    """Per-metric medians across same-sector peers on the same snapshot day.

    Only peers with a fundamentals snapshot for ``as_of`` contribute —
    stale snapshots would silently skew the comparison.
    """
    if sector is None:
        return {}
    rows = (
        await session.execute(
            select(FundamentalsSnapshot.json_payload).where(
                FundamentalsSnapshot.as_of == as_of,
                Company.sector == sector,
                Company.active.is_(True),
                FundamentalsSnapshot.ticker == Company.ticker,
            )
        )
    ).scalars()
    buckets: dict[str, list[float]] = {}
    for payload in rows:
        for metric in _METRICS:
            value = payload.get(metric)
            if isinstance(value, int | float):
                buckets.setdefault(metric, []).append(float(value))
    return {
        metric: median
        for metric, values in buckets.items()
        if (median := _median(values)) is not None
    }


def _comparisons(
    payload: dict[str, Any] | None,
    medians: dict[str, float],
    *,
    has_sector: bool,
) -> list[MetricComparison]:
    """Build the metric grid with N/A-with-reason semantics (§4.3)."""
    if payload is None:
        return [
            MetricComparison(metric=metric, reason="no fundamentals data synced yet")
            for metric in _METRICS
        ]

    comparisons: list[MetricComparison] = []
    for metric in _METRICS:
        raw = payload.get(metric)
        value = float(raw) if isinstance(raw, int | float) else None
        reason: str | None = None
        if value is None:
            reason = "not provided by the data source"

        sector_median: float | None = None
        delta: float | None = None
        delta_pct: float | None = None
        if not has_sector:
            reason = reason or "company has no sector — no peer comparison"
        elif metric not in medians:
            reason = reason or "no sector peer data for this metric"
        else:
            sector_median = medians[metric]
            if value is not None:
                delta = value - sector_median
                # A % of a zero or negative median is undefined or sign-flipped.
                delta_pct = delta / sector_median if sector_median > 0 else None

        comparisons.append(
            MetricComparison(
                metric=metric,
                value=value,
                sector_median=sector_median,
                delta=delta,
                delta_pct=delta_pct,
                reason=reason,
            )
        )
    return comparisons


@router.get("/company/{ticker}", response_model=CompanyResponse)
async def get_company(ticker: str, session: AsyncSession = _DB_SESSION) -> CompanyResponse:
    """Company profile, price metadata, and fundamentals vs sector (§7.2)."""
    ticker = ticker.upper()
    company = await _require_company(session, ticker)
    price = await _price_meta(session, ticker)

    snapshot = (
        await session.execute(
            select(FundamentalsSnapshot)
            .where(FundamentalsSnapshot.ticker == ticker)
            .order_by(FundamentalsSnapshot.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    medians = (
        await _sector_medians(session, company.sector, snapshot.as_of)
        if snapshot is not None
        else {}
    )
    return CompanyResponse(
        profile=CompanyProfile(
            ticker=company.ticker,
            name=company.name,
            exchange=company.exchange,
            sector=company.sector,
            industry=company.industry,
            currency=company.currency,
            is_sp500=company.is_sp500,
            is_eurostoxx50=company.is_eurostoxx50,
            is_dax=company.is_dax,
        ),
        price=price,
        fundamentals_as_of=snapshot.as_of.isoformat() if snapshot is not None else None,
        fundamentals=_comparisons(
            snapshot.json_payload if snapshot is not None else None,
            medians,
            has_sector=company.sector is not None,
        ),
    )
