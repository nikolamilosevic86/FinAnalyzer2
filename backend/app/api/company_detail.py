"""Company detail endpoints (P5.2, design §7.2).

- ``GET /company/{ticker}/prices`` — daily OHLCV bars, bounded window.
- ``GET /company/{ticker}/analysts`` — consensus snapshot + distribution.
- ``GET /company/{ticker}/intrinsic-value`` — Graham V/MoS **with every
  raw input** (the explainability contract: the mapping is never the only
  thing visible, §6.6).
- ``GET /company/{ticker}/executives`` — officers + a six-month insider
  net summary.
- ``GET /company/{ticker}/peers`` — same-sector peers with their latest
  composite scores.

Unknown/inactive tickers → 404 with a generic message; missing data is
N/A with a reason — never 0 (§4.3 data-gap rules).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.company import _require_company
from app.api.deps import get_db_session
from app.db.models import (
    AnalystData,
    Company,
    CompositeScore,
    Executive,
    InsiderTx,
    PriceDaily,
    ValuationGraham,
)

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)

# Bounded price window (working agreement §2: bounded inputs).
_MIN_PRICE_DAYS = 1
_MAX_PRICE_DAYS = 3650
# Insider summary window (design §4.3 section 7: six-month net).
_INSIDER_WINDOW_DAYS = 183  # ~6 months


class PriceBar(BaseModel):
    """One daily OHLCV bar."""

    date: str = Field(description="Bar date (ISO)")
    open: float = Field(description="Open")
    high: float = Field(description="High")
    low: float = Field(description="Low")
    close: float = Field(description="Close")
    adj_close: float = Field(description="Adjusted close")
    volume: int = Field(description="Volume")


class PricesResponse(BaseModel):
    """Response of ``GET /company/{ticker}/prices``."""

    ticker: str = Field(description="The requested ticker")
    bars: list[PriceBar] = Field(description="Daily bars, oldest first")


class AnalystsResponse(BaseModel):
    """Response of ``GET /company/{ticker}/analysts``."""

    consensus: str | None = Field(default=None, description="Consensus rating label")
    mean_target: float | None = Field(default=None, description="Mean price target")
    low_target: float | None = Field(default=None, description="Low target")
    high_target: float | None = Field(default=None, description="High target")
    analyst_count: int | None = Field(default=None, description="Covering analysts")
    distribution: dict[str, int] | None = Field(
        default=None, description="Rating distribution (five buckets)"
    )
    as_of: str | None = Field(default=None, description="Snapshot date (ISO)")
    reason: str | None = Field(
        default=None, description="Why the data is N/A (§4.3 data-gap rules)"
    )


class IntrinsicValueResponse(BaseModel):
    """Response of ``GET /company/{ticker}/intrinsic-value``."""

    intrinsic_v: float | None = Field(default=None, description="Graham intrinsic value V")
    price: float | None = Field(default=None, description="Price used for MoS")
    margin_of_safety: float | None = Field(
        default=None, description="(V − price) / V as a decimal fraction"
    )
    inputs: dict[str, float] | None = Field(
        default=None, description="Raw inputs: eps, growth_g, bond_yield_y"
    )
    as_of: str | None = Field(default=None, description="Computation date (ISO)")
    reason: str | None = Field(
        default=None, description="Why the value is N/A (§4.3 data-gap rules)"
    )


class ExecutiveRow(BaseModel):
    """One company officer."""

    name: str = Field(description="Officer name")
    title: str | None = Field(default=None, description="Title")
    age: int | None = Field(default=None, description="Age")
    since: int | None = Field(default=None, description="In role since (year)")


class InsiderSummary(BaseModel):
    """Six-month insider-transaction net (§4.3 section 7)."""

    net_shares_6m: int = Field(description="Net shares bought − sold over 6 months")
    buys_6m: int = Field(description="Buy transactions over 6 months")
    sells_6m: int = Field(description="Sell transactions over 6 months")


class ExecutivesResponse(BaseModel):
    """Response of ``GET /company/{ticker}/executives``."""

    executives: list[ExecutiveRow] = Field(description="Officers")
    insider_summary: InsiderSummary | None = Field(
        default=None, description="Six-month insider net (None when no transactions)"
    )
    reason: str | None = Field(
        default=None, description="Why the list is empty (§4.3 data-gap rules)"
    )


class PeerRow(BaseModel):
    """One same-sector peer with its latest composite score."""

    ticker: str = Field(description="Peer ticker")
    name: str = Field(description="Peer name")
    score: float = Field(description="Latest composite score 0–100")
    grade: str = Field(description="Letter grade A–E")
    rank: int = Field(description="Rank in the latest run")


class PeersResponse(BaseModel):
    """Response of ``GET /company/{ticker}/peers``."""

    ticker: str = Field(description="The requested ticker")
    sector: str | None = Field(default=None, description="The peer-group sector")
    peers: list[PeerRow] = Field(description="Same-sector peers, best score first")


def _float_or_none(value: Any) -> float | None:
    """Coerce a numeric DB value to float; None otherwise."""
    return float(value) if value is not None else None


@router.get("/company/{ticker}/prices", response_model=PricesResponse)
async def company_prices(
    ticker: str,
    session: AsyncSession = _DB_SESSION,
    days: int = Query(
        default=90,
        ge=_MIN_PRICE_DAYS,
        le=_MAX_PRICE_DAYS,
        description=f"Lookback window in days ({_MIN_PRICE_DAYS}–{_MAX_PRICE_DAYS})",
    ),
) -> PricesResponse:
    """Daily OHLCV bars for one company, oldest first (design §7.2)."""
    ticker = ticker.upper()
    await _require_company(session, ticker)
    cutoff = date.today() - timedelta(days=days)
    rows = (
        await session.execute(
            select(PriceDaily)
            .where(PriceDaily.ticker == ticker, PriceDaily.date >= cutoff)
            .order_by(PriceDaily.date.asc())
        )
    ).scalars()
    return PricesResponse(
        ticker=ticker,
        bars=[
            PriceBar(
                date=bar.date.isoformat(),
                open=float(bar.open),
                high=float(bar.high),
                low=float(bar.low),
                close=float(bar.close),
                adj_close=float(bar.adj_close),
                volume=bar.volume,
            )
            for bar in rows
        ],
    )


@router.get("/company/{ticker}/analysts", response_model=AnalystsResponse)
async def company_analysts(ticker: str, session: AsyncSession = _DB_SESSION) -> AnalystsResponse:
    """The latest analyst consensus snapshot (design §7.2)."""
    ticker = ticker.upper()
    await _require_company(session, ticker)
    snapshot = (
        await session.execute(
            select(AnalystData)
            .where(AnalystData.ticker == ticker)
            .order_by(AnalystData.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if snapshot is None:
        return AnalystsResponse(reason="no analyst data synced yet")
    return AnalystsResponse(
        consensus=snapshot.consensus,
        mean_target=_float_or_none(snapshot.mean_target),
        low_target=_float_or_none(snapshot.low_target),
        high_target=_float_or_none(snapshot.high_target),
        analyst_count=snapshot.analyst_count,
        distribution=(snapshot.distribution_json or None),
        as_of=snapshot.as_of.isoformat(),
    )


@router.get("/company/{ticker}/intrinsic-value", response_model=IntrinsicValueResponse)
async def company_intrinsic_value(
    ticker: str, session: AsyncSession = _DB_SESSION
) -> IntrinsicValueResponse:
    """The latest Graham valuation with all raw inputs (§6.6 contract)."""
    ticker = ticker.upper()
    await _require_company(session, ticker)
    row = (
        await session.execute(
            select(ValuationGraham)
            .where(ValuationGraham.ticker == ticker)
            .order_by(ValuationGraham.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return IntrinsicValueResponse(reason="no intrinsic-value computation available yet")
    inputs = {key: _float_or_none(getattr(row, key)) for key in ("eps", "growth_g", "bond_yield_y")}
    inputs = {key: value for key, value in inputs.items() if value is not None}
    return IntrinsicValueResponse(
        intrinsic_v=_float_or_none(row.intrinsic_v),
        price=_float_or_none(row.price),
        margin_of_safety=_float_or_none(row.margin_of_safety),
        inputs=inputs or None,
        as_of=row.as_of.isoformat(),
    )


@router.get("/company/{ticker}/executives", response_model=ExecutivesResponse)
async def company_executives(
    ticker: str, session: AsyncSession = _DB_SESSION
) -> ExecutivesResponse:
    """Officers plus the six-month insider-transaction net (§4.3)."""
    ticker = ticker.upper()
    await _require_company(session, ticker)
    officers = (
        await session.execute(
            select(Executive).where(Executive.ticker == ticker).order_by(Executive.exec_id.asc())
        )
    ).scalars()

    cutoff = datetime.now(tz=UTC).date() - timedelta(days=_INSIDER_WINDOW_DAYS)
    tx_rows = (
        await session.execute(
            select(InsiderTx.tx_type, func.coalesce(InsiderTx.shares, 0)).where(
                InsiderTx.ticker == ticker, InsiderTx.tx_date >= cutoff
            )
        )
    ).all()
    insider_summary: InsiderSummary | None = None
    if tx_rows:
        buys = sum(1 for tx_type, _ in tx_rows if tx_type == "buy")
        sells = sum(1 for tx_type, _ in tx_rows if tx_type == "sell")
        net = sum(shares if tx_type == "buy" else -shares for tx_type, shares in tx_rows)
        insider_summary = InsiderSummary(net_shares_6m=net, buys_6m=buys, sells_6m=sells)

    rows = list(officers)
    return ExecutivesResponse(
        executives=[
            ExecutiveRow(name=o.name, title=o.title, age=o.age, since=o.since) for o in rows
        ],
        insider_summary=insider_summary,
        reason=None if rows else "no executive data synced yet",
    )


@router.get("/company/{ticker}/peers", response_model=PeersResponse)
async def company_peers(ticker: str, session: AsyncSession = _DB_SESSION) -> PeersResponse:
    """Same-sector peers with their latest composite scores (§7.2)."""
    ticker = ticker.upper()
    company = await _require_company(session, ticker)

    latest_run = await session.scalar(
        select(CompositeScore.run_id).order_by(CompositeScore.computed_at.desc()).limit(1)
    )
    peers: list[PeerRow] = []
    if latest_run is not None and company.sector is not None:
        rows = (
            await session.execute(
                select(CompositeScore, Company.name)
                .join(Company, Company.ticker == CompositeScore.ticker)
                .where(
                    CompositeScore.run_id == latest_run,
                    Company.sector == company.sector,
                    Company.active.is_(True),
                    CompositeScore.ticker != ticker,
                )
                .order_by(CompositeScore.score.desc())
            )
        ).all()
        peers = [
            PeerRow(
                ticker=score.ticker,
                name=name,
                score=float(score.score),
                grade=score.grade,
                rank=score.rank,
            )
            for score, name in rows
        ]
    return PeersResponse(ticker=ticker, sector=company.sector, peers=peers)
