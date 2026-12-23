"""Ranking & universe endpoints (P2.7, design §7.2).

- ``GET /api/v1/ranking`` — latest published run, sorted by composite
  score desc, server-side filters (sector, min_score, universe, tickers),
  bounded pagination (page_size ≤ 200), ETag derived from the run_id.
- ``GET /api/v1/universe`` — the tracked companies with the same
  ``tickers=`` explicit-list filter (watchlist) and ``index=europe``.
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import get_db_session
from app.db.models import Company, CompositeScore, Score
from app.scoring.pipeline import risk_band

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)
# Bounded pagination (working agreement §2: page_size ≤ 200).
_MAX_PAGE_SIZE = 200


class RankingRow(BaseModel):
    """One ranked row of the dashboard."""

    ticker: str = Field(description="Ticker symbol")
    name: str = Field(description="Company name")
    sector: str | None = Field(default=None, description="Sector")
    currency: str = Field(description="Reporting currency (§5.1.5)")
    score: float = Field(description="Composite score 0–100")
    grade: str = Field(description="Letter grade A–E")
    rank: int = Field(description="Rank in this run")
    rank_change: int | None = Field(
        default=None,
        description="▲/▼ vs previous published run (positive = improved); None = first run",
    )
    pillars: dict[str, float] = Field(description="Per-pillar normalized scores")
    risk_band: Literal["Low", "Moderate", "High"] | None = Field(
        default=None,
        description="Annualized-volatility band (Low < 20% ≤ Moderate ≤ 35% < High); null = N/A",
    )
    annualized_vol: float | None = Field(
        default=None, description="Annualized 1y volatility, decimal fraction; null = N/A"
    )
    dividend_yield: float | None = Field(
        default=None, description="Dividend yield, decimal fraction; null = N/A"
    )


class RankingResponse(BaseModel):
    """Response of ``GET /ranking``."""

    run_id: str = Field(description="The published scoring run")
    computed_at: str = Field(description="Run timestamp (ISO 8601)")
    total: int = Field(description="Total rows across all pages")
    page: int = Field(description="Current page (1-based)")
    page_size: int = Field(description="Rows per page")
    rows: list[RankingRow] = Field(description="The ranked rows")


class UniverseRow(BaseModel):
    """One tracked company."""

    ticker: str = Field(description="Ticker symbol")
    name: str = Field(description="Company name")
    sector: str | None = Field(default=None, description="Sector")
    currency: str = Field(description="Reporting currency")
    is_sp500: bool = Field(description="S&P 500 member")
    is_eurostoxx50: bool = Field(description="Euro Stoxx 50 member")
    is_dax: bool = Field(description="DAX member")


class UniverseResponse(BaseModel):
    """Response of ``GET /universe``."""

    total: int = Field(description="Total rows across all pages")
    page: int = Field(description="Current page (1-based)")
    page_size: int = Field(description="Rows per page")
    rows: list[UniverseRow] = Field(description="The companies")


async def _latest_run(session: AsyncSession) -> str | None:
    """The most recent published run_id (max computed_at)."""
    return await session.scalar(
        select(CompositeScore.run_id).order_by(CompositeScore.computed_at.desc()).limit(1)
    )


async def _previous_run_ranks(session: AsyncSession, *, exclude_run_id: str) -> dict[str, int]:
    """Ticker → rank in the run immediately before ``exclude_run_id``.

    The previous run is the one with the greatest ``computed_at`` strictly
    less than the current run's — a re-run of the same instant does not
    count as "previous".
    """
    current_computed_at = await session.scalar(
        select(CompositeScore.computed_at).where(CompositeScore.run_id == exclude_run_id).limit(1)
    )
    if current_computed_at is None:
        return {}
    previous_run_id = await session.scalar(
        select(CompositeScore.run_id)
        .where(CompositeScore.computed_at < current_computed_at)
        .order_by(CompositeScore.computed_at.desc())
        .limit(1)
    )
    if previous_run_id is None:
        return {}
    rows = (
        await session.execute(
            select(CompositeScore.ticker, CompositeScore.rank).where(
                CompositeScore.run_id == previous_run_id
            )
        )
    ).all()
    return dict(rows)


async def _run_rows(
    session: AsyncSession, run_id: str, tickers: list[str] | None = None
) -> list[dict[str, Any]]:
    """All composite + pillar rows for one run, joined with company data."""
    company_alias = aliased(Company)
    query = (
        select(
            CompositeScore.ticker,
            CompositeScore.score,
            CompositeScore.grade,
            CompositeScore.rank,
            company_alias.name,
            company_alias.sector,
            company_alias.currency,
            CompositeScore.annualized_vol,
            CompositeScore.dividend_yield,
            company_alias.is_sp500,
            company_alias.is_eurostoxx50,
            company_alias.is_dax,
        )
        .join(company_alias, company_alias.ticker == CompositeScore.ticker)
        .where(
            CompositeScore.run_id == run_id,
            company_alias.active.is_(True),  # delisted never rank (§4.2)
        )
        .order_by(CompositeScore.rank.asc())
    )
    if tickers is not None:
        query = query.where(CompositeScore.ticker.in_(tickers))
    rows = (await session.execute(query)).all()

    pillar_rows = (
        await session.execute(
            select(Score.ticker, Score.pillar, Score.normalized).where(Score.run_id == run_id)
        )
    ).all()
    pillars: dict[str, dict[str, float]] = {}
    for ticker, pillar, normalized in pillar_rows:
        pillars.setdefault(ticker, {})[pillar] = float(normalized or 0.0)

    return [
        {
            "ticker": ticker,
            "score": float(score),
            "grade": grade,
            "rank": rank,
            "name": name,
            "sector": sector,
            "currency": currency,
            "pillars": pillars.get(ticker, {}),
            "annualized_vol": float(vol) if vol is not None else None,
            "dividend_yield": float(dividend) if dividend is not None else None,
            "is_sp500": bool(is_sp500),
            "is_europe": bool(is_eurostoxx50) or bool(is_dax),
        }
        for (
            ticker,
            score,
            grade,
            rank,
            name,
            sector,
            currency,
            vol,
            dividend,
            is_sp500,
            is_eurostoxx50,
            is_dax,
        ) in rows
    ]


def _apply_filters(
    rows: list[dict[str, Any]],
    *,
    sector: str | None,
    min_score: float | None,
    universe: Literal["sp500", "europe", "all"] | None,
) -> list[dict[str, Any]]:
    """Server-side filters over the run rows."""
    filtered = rows
    if sector is not None:
        filtered = [row for row in filtered if row["sector"] == sector]
    if min_score is not None:
        filtered = [row for row in filtered if row["score"] >= min_score]
    if universe == "sp500":
        filtered = [row for row in filtered if row["is_sp500"]]
    elif universe == "europe":
        filtered = [row for row in filtered if row["is_europe"]]
    return filtered


def _etag_for(run_id: str, count: int) -> str:
    """ETag derived from the run_id + row count (changes when the run does)."""
    digest = hashlib.sha256(f"{run_id}:{count}".encode()).hexdigest()[:32]
    return f'"{digest}"'


def _rank_delta(previous_rank: int | None, current_rank: int) -> int | None:
    """▲/▼ delta: positive = improved (rank number decreased)."""
    if previous_rank is None:
        return None
    return previous_rank - current_rank


@router.get("/ranking", response_model=RankingResponse)
async def get_ranking(
    response: Response,
    session: AsyncSession = _DB_SESSION,
    page: int = Query(default=1, ge=1, description="1-based page"),
    page_size: int = Query(
        default=50, ge=1, le=_MAX_PAGE_SIZE, description="Rows per page (≤ 200)"
    ),
    sector: str | None = Query(default=None, description="Filter by sector"),
    min_score: float | None = Query(
        default=None, ge=0, le=100, description="Minimum composite score"
    ),
    universe: Literal["sp500", "europe", "all"] | None = Query(
        default=None, description="Universe filter"
    ),
    tickers: str | None = Query(
        default=None, description="Comma-separated explicit list (watchlist)"
    ),
) -> RankingResponse:
    """The ranked dashboard for the latest published run (design §7.2)."""
    run_id = await _latest_run(session)
    if run_id is None:
        return RankingResponse(
            run_id="", computed_at="", total=0, page=page, page_size=page_size, rows=[]
        )

    explicit = [t.strip().upper() for t in tickers.split(",") if t.strip()] if tickers else None
    all_rows = await _run_rows(session, run_id, tickers=explicit)
    filtered = _apply_filters(all_rows, sector=sector, min_score=min_score, universe=universe)

    total = len(filtered)
    start = (page - 1) * page_size
    page_rows = filtered[start : start + page_size]

    computed_at = await session.scalar(
        select(CompositeScore.computed_at).where(CompositeScore.run_id == run_id).limit(1)
    )
    previous_ranks = await _previous_run_ranks(session, exclude_run_id=run_id)
    response.headers["ETag"] = _etag_for(run_id, total)
    return RankingResponse(
        run_id=run_id,
        computed_at=computed_at.isoformat() if computed_at else "",
        total=total,
        page=page,
        page_size=page_size,
        rows=[
            RankingRow(
                ticker=row["ticker"],
                name=row["name"],
                sector=row["sector"],
                currency=row["currency"],
                score=row["score"],
                grade=row["grade"],
                rank=row["rank"],
                rank_change=_rank_delta(previous_ranks.get(row["ticker"]), row["rank"]),
                pillars=row["pillars"],
                risk_band=risk_band(row["annualized_vol"]),
                annualized_vol=row["annualized_vol"],
                dividend_yield=row["dividend_yield"],
            )
            for row in page_rows
        ],
    )


@router.get("/universe", response_model=UniverseResponse)
async def get_universe(
    session: AsyncSession = _DB_SESSION,
    page: int = Query(default=1, ge=1, description="1-based page"),
    page_size: int = Query(
        default=100, ge=1, le=_MAX_PAGE_SIZE, description="Rows per page (≤ 200)"
    ),
    index: Literal["europe", "sp500"] | None = Query(default=None, description="Index filter"),
    tickers: str | None = Query(
        default=None, description="Comma-separated explicit list (watchlist)"
    ),
) -> UniverseResponse:
    """The tracked companies (design §7.2; watchlist via ``tickers=``)."""
    query = select(Company).where(Company.active.is_(True)).order_by(Company.ticker)
    if index == "europe":
        query = query.where((Company.is_eurostoxx50.is_(True)) | (Company.is_dax.is_(True)))
    elif index == "sp500":
        query = query.where(Company.is_sp500.is_(True))
    if tickers:
        explicit = [t.strip().upper() for t in tickers.split(",") if t.strip()]
        query = query.where(Company.ticker.in_(explicit))

    all_rows = (await session.execute(query)).scalars().all()
    total = len(all_rows)
    start = (page - 1) * page_size
    page_rows = all_rows[start : start + page_size]
    return UniverseResponse(
        total=total,
        page=page,
        page_size=page_size,
        rows=[
            UniverseRow(
                ticker=row.ticker,
                name=row.name,
                sector=row.sector,
                currency=row.currency,
                is_sp500=row.is_sp500,
                is_eurostoxx50=row.is_eurostoxx50,
                is_dax=row.is_dax,
            )
            for row in page_rows
        ],
    )
