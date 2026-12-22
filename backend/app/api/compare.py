"""Compare endpoint (P5.6, F17, design §7.2).

``GET /api/v1/compare?tickers=A,B,C`` — 2–4 tickers side by side: the
latest composite + pillar scores and the fundamentals metrics, each with
its delta vs the **group median** (the comparison group is the requested
set, not the sector). Five or more tickers → 422 (bounded comparison);
fewer than two → 422; an unknown ticker → 404 with a generic message.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.company import _require_company
from app.api.deps import get_db_session
from app.api.ranking import _previous_run_ranks, _rank_delta
from app.db.models import Company, CompositeScore, FundamentalsSnapshot, Score

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)

# Bounded comparison size (design §4.3: the side-by-side grid is built
# for 2–4 names; more degrades readability and query cost).
_MIN_TICKERS = 2
_MAX_TICKERS = 4

# Metrics surfaced in the comparison grid (same set as the company page).
_METRICS = ("pe_ratio", "forward_pe", "pb_ratio", "ps_ratio", "market_cap", "dividend_yield")


class CompositeSummary(BaseModel):
    """The composite score of one run."""

    score: float = Field(description="Composite score 0–100")
    grade: str = Field(description="Letter grade A–E")
    rank: int = Field(description="Rank in the run")
    rank_change: int | None = Field(
        default=None,
        description="▲/▼ vs previous published run (positive = improved); None = first run",
    )


class MetricComparison(BaseModel):
    """One metric with its delta vs the group median."""

    metric: str = Field(description="Metric name")
    value: float | None = Field(default=None, description="This company's value")
    group_median: float | None = Field(default=None, description="Median across the set")
    delta: float | None = Field(default=None, description="value − group_median")
    reason: str | None = Field(
        default=None, description="Why the value is N/A (§4.3 data-gap rules)"
    )


class CompareRow(BaseModel):
    """One company's side of the comparison."""

    ticker: str = Field(description="Ticker symbol")
    name: str = Field(description="Company name")
    sector: str | None = Field(default=None, description="Sector")
    currency: str = Field(description="Reporting currency (§5.1.5)")
    composite: CompositeSummary | None = Field(
        default=None, description="Latest composite (None when never scored)"
    )
    pillars: dict[str, float] = Field(description="Pillar → normalized score")
    metrics: list[MetricComparison] = Field(description="Metrics vs the group median")


class CompareResponse(BaseModel):
    """Response of ``GET /compare``."""

    tickers: list[str] = Field(description="The compared tickers, in request order")
    rows: list[CompareRow] = Field(description="One row per ticker")


def _median(values: list[float]) -> float | None:
    """The median of a non-empty list; None otherwise."""
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


@router.get("/compare", response_model=CompareResponse)
async def compare_tickers(
    session: AsyncSession = _DB_SESSION,
    tickers: str = Query(description="Comma-separated tickers (2–4)"),
) -> CompareResponse:
    """Compare 2–4 tickers side by side (design §7.2, F17)."""
    requested = [t.strip().upper() for t in tickers.split(",") if t.strip()]
    if not (_MIN_TICKERS <= len(requested) <= _MAX_TICKERS):
        raise HTTPException(
            status_code=422,
            detail=f"compare accepts between {_MIN_TICKERS} and {_MAX_TICKERS} tickers",
        )
    # Unknown tickers 404 generically (same contract as the company page).
    for ticker in requested:
        await _require_company(session, ticker)

    latest_run = await session.scalar(
        select(CompositeScore.run_id).order_by(CompositeScore.computed_at.desc()).limit(1)
    )
    previous_ranks = (
        await _previous_run_ranks(session, exclude_run_id=latest_run)
        if latest_run is not None
        else {}
    )

    companies = (
        (await session.execute(select(Company).where(Company.ticker.in_(requested))))
        .scalars()
        .all()
    )
    by_ticker = {company.ticker: company for company in companies}

    composite_rows: dict[str, CompositeScore] = {}
    pillar_rows: dict[str, dict[str, float]] = {}
    if latest_run is not None:
        for row in (
            await session.execute(
                select(CompositeScore).where(
                    CompositeScore.run_id == latest_run,
                    CompositeScore.ticker.in_(requested),
                )
            )
        ).scalars():
            composite_rows[row.ticker] = row
        for ticker, pillar, normalized in (
            await session.execute(
                select(Score.ticker, Score.pillar, Score.normalized).where(
                    Score.run_id == latest_run, Score.ticker.in_(requested)
                )
            )
        ).all():
            pillar_rows.setdefault(ticker, {})[pillar] = float(normalized or 0.0)

    # Latest fundamentals snapshot per ticker (for the metric grid).
    snapshots: dict[str, dict[str, float | int | str | None]] = {}
    for ticker in requested:
        snapshot = (
            await session.execute(
                select(FundamentalsSnapshot)
                .where(FundamentalsSnapshot.ticker == ticker)
                .order_by(FundamentalsSnapshot.as_of.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if snapshot is not None:
            snapshots[ticker] = snapshot.json_payload

    # Group medians across the requested set (None-valued metrics excluded).
    medians: dict[str, float] = {}
    for metric in _METRICS:
        values = [
            float(value)
            for payload in snapshots.values()
            if isinstance(value := payload.get(metric), int | float)
        ]
        median = _median(values)
        if median is not None:
            medians[metric] = median

    rows: list[CompareRow] = []
    for ticker in requested:
        company = by_ticker[ticker]
        composite = composite_rows.get(ticker)
        payload = snapshots.get(ticker)
        metrics: list[MetricComparison] = []
        for metric in _METRICS:
            raw = payload.get(metric) if payload else None
            value = float(raw) if isinstance(raw, int | float) else None
            group_median = medians.get(metric)
            metrics.append(
                MetricComparison(
                    metric=metric,
                    value=value,
                    group_median=group_median,
                    delta=(value - group_median)
                    if value is not None and group_median is not None
                    else None,
                    reason=None if value is not None else "not provided by the data source",
                )
            )
        rows.append(
            CompareRow(
                ticker=ticker,
                name=company.name,
                sector=company.sector,
                currency=company.currency,
                composite=(
                    CompositeSummary(
                        score=float(composite.score),
                        grade=composite.grade,
                        rank=composite.rank,
                        rank_change=_rank_delta(previous_ranks.get(ticker), composite.rank),
                    )
                    if composite is not None
                    else None
                ),
                pillars=pillar_rows.get(ticker, {}),
                metrics=metrics,
            )
        )
    return CompareResponse(tickers=requested, rows=rows)
