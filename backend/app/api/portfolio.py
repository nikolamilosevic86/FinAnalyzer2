"""Portfolio endpoints (P6.4, design §7.2).

- ``POST /portfolio/optimize`` — run the optimizer over the scored pool
  and persist the result. Parameter ranges validated (N 5–50, caps
  5–25%, sector cap 0–50%); a too-small pool blocks with the shortfall
  named; infeasible sets return an actionable message.
- ``GET /portfolio`` — saved-portfolios landing state.
- ``GET /portfolio/{id}`` — one saved portfolio, reloaded identically.
- ``GET /portfolio/{id}/frontier`` — the frontier points.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.db.models import Portfolio, PortfolioHolding, PortfolioMetrics
from app.portfolio.service import (
    CandidatePoolTooSmallError,
    persist_portfolio,
    run_portfolio_optimization,
)

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)


class OptimizeRequest(BaseModel):
    """The optimization request body (§4.4 wizard parameters)."""

    n_assets: int = Field(default=10, ge=5, le=50, description="Number of names (5–50)")
    universe: Literal["all", "sp500", "europe"] = Field(
        default="all", description="all | sp500 | europe"
    )
    max_weight: float = Field(default=0.25, ge=0.05, le=0.25, description="Per-name cap (5–25%)")
    sector_cap: float = Field(default=0.50, gt=0.0, le=0.50, description="Sector cap (0–50%)")
    min_weight: float = Field(default=0.02, ge=0.0, le=0.10, description="Min-weight floor")
    gamma: float = Field(default=2.5, gt=0.0, description="Risk-aversion coefficient")
    min_adv_usd: float = Field(
        default=250_000, ge=0.0, description="Liquidity floor (USD daily ADV)"
    )
    include_frontier: bool = Field(default=True, description="Compute the frontier")


class Holding(BaseModel):
    """One holding with its sector and fractional risk contribution."""

    ticker: str = Field(description="The holding ticker")
    weight: float = Field(description="Portfolio weight (0–1)")
    sector: str | None = Field(default=None, description="The company's sector")
    risk_contribution: float = Field(
        description="Fractional share of total portfolio risk (sums to 1)"
    )


class CorrelationMatrix(BaseModel):
    """The correlation matrix of the selected names (heatmap input)."""

    tickers: list[str] = Field(description="Row/column order of the matrix")
    matrix: list[list[float]] = Field(description="N×N correlation matrix, unit diagonal")


class OptimizeResponse(BaseModel):
    """Response of ``POST /portfolio/optimize``."""

    portfolio_id: str = Field(description="The saved portfolio id")
    status: str = Field(description="ok")
    weights: dict[str, float] = Field(description="Ticker → weight")
    metrics: dict[str, float] = Field(description="exp_return / exp_vol / sharpe / effective_n")
    frontier: list[dict[str, Any]] | None = Field(
        default=None, description="min_vol / max_sharpe / user points"
    )
    explanation: str = Field(description="Rule-based explanation of the outcome")
    binding_constraints: list[str] | None = Field(
        default=None, description="Constraints the optimizer wanted to violate"
    )
    dropped: list[str] = Field(default_factory=list, description="Names dropped below the floor")
    fx_rates_used: dict[str, float] = Field(
        default_factory=dict, description="FX rates used for the liquidity floor"
    )
    holdings: list[Holding] = Field(
        default_factory=list, description="Per-holding sector + risk contribution"
    )
    correlation: CorrelationMatrix | None = Field(
        default=None, description="Correlation matrix of the selected names"
    )


class PortfolioSummary(BaseModel):
    """One saved portfolio in the landing list."""

    portfolio_id: str = Field(description="The portfolio id")
    created_at: str = Field(description="Creation timestamp (ISO 8601)")
    universe: str = Field(description="The universe filter used")
    n_holdings: int = Field(description="Number of holdings")
    status: str = Field(description="ok | infeasible")


class PortfolioListResponse(BaseModel):
    """Response of ``GET /portfolio``."""

    portfolios: list[PortfolioSummary] = Field(description="Saved portfolios, newest first")


class PortfolioDetailResponse(BaseModel):
    """Response of ``GET /portfolio/{id}``."""

    portfolio_id: str = Field(description="The portfolio id")
    created_at: str = Field(description="Creation timestamp (ISO 8601)")
    params: dict[str, Any] = Field(description="The request parameters")
    weights: dict[str, float] = Field(description="Ticker → weight")
    metrics: dict[str, float] = Field(description="Aggregate metrics")
    explanation: str | None = Field(default=None, description="Rule-based explanation")
    binding_constraints: list[str] | None = Field(
        default=None, description="Binding constraints at optimization time"
    )


class FrontierResponse(BaseModel):
    """Response of ``GET /portfolio/{id}/frontier``."""

    portfolio_id: str = Field(description="The portfolio id")
    points: list[dict[str, Any]] | None = Field(description="The frontier points")


@router.post("/portfolio/optimize", response_model=OptimizeResponse)
async def optimize(body: OptimizeRequest, session: AsyncSession = _DB_SESSION) -> OptimizeResponse:
    """Run the optimizer over the scored pool and persist (§4.4)."""
    try:
        result = await run_portfolio_optimization(session, body.model_dump())
    except CandidatePoolTooSmallError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await persist_portfolio(session, result)
    return OptimizeResponse(
        portfolio_id=result.portfolio_id,
        status="ok",
        weights=result.weights,
        metrics=result.metrics,
        frontier=result.frontier,
        explanation=result.explanation,
        binding_constraints=result.binding_constraints,
        dropped=result.dropped,
        fx_rates_used=result.fx_rates_used,
        holdings=[
            Holding(
                ticker=h["ticker"],
                weight=h["weight"],
                sector=h["sector"],
                risk_contribution=h["risk_contribution"],
            )
            for h in result.holdings
        ],
        correlation=CorrelationMatrix(**result.correlation) if result.correlation else None,
    )


@router.get("/portfolio", response_model=PortfolioListResponse)
async def list_portfolios(session: AsyncSession = _DB_SESSION) -> PortfolioListResponse:
    """The saved-portfolios landing state (§4.4)."""
    rows = (
        await session.execute(select(Portfolio).order_by(Portfolio.created_at.desc()).limit(100))
    ).scalars()
    summaries: list[PortfolioSummary] = []
    for row in rows:
        n_holdings = await session.scalar(
            select(func.count())
            .select_from(PortfolioHolding)
            .where(
                PortfolioHolding.portfolio_id == row.portfolio_id,
                PortfolioHolding.weight > 0,
            )
        )
        summaries.append(
            PortfolioSummary(
                portfolio_id=row.portfolio_id,
                created_at=row.created_at.isoformat(),
                universe=row.universe,
                n_holdings=int(n_holdings or 0),
                status=row.status,
            )
        )
    return PortfolioListResponse(portfolios=summaries)


async def _require_portfolio(session: AsyncSession, portfolio_id: str) -> Portfolio:
    """The portfolio row, or 404 with a generic message."""
    row = await session.get(Portfolio, portfolio_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Portfolio not found")
    return row


@router.get("/portfolio/{portfolio_id}", response_model=PortfolioDetailResponse)
async def get_portfolio(
    portfolio_id: str, session: AsyncSession = _DB_SESSION
) -> PortfolioDetailResponse:
    """One saved portfolio, reloaded identically (§4.4)."""
    row = await _require_portfolio(session, portfolio_id)
    holdings = (
        await session.execute(
            select(PortfolioHolding).where(PortfolioHolding.portfolio_id == portfolio_id)
        )
    ).scalars()
    metrics = await session.get(PortfolioMetrics, portfolio_id)
    weights = {holding.ticker: float(holding.weight) for holding in holdings}
    metric_dict: dict[str, float] = {}
    binding: list[str] | None = None
    explanation: str | None = None
    if metrics is not None:
        # A metric that was not stored is left out (N/A), never reported as 0.
        stored = {
            "exp_return": metrics.exp_return,
            "exp_vol": metrics.exp_vol,
            "sharpe": metrics.sharpe,
            "effective_n": metrics.effective_n,
        }
        metric_dict = {name: float(value) for name, value in stored.items() if value is not None}
        payload = metrics.binding_constraints_json or {}
        binding = payload.get("binding")
        explanation = payload.get("explanation")
    return PortfolioDetailResponse(
        portfolio_id=row.portfolio_id,
        created_at=row.created_at.isoformat(),
        params=row.params_json,
        weights=weights,
        metrics=metric_dict,
        binding_constraints=binding,
        explanation=explanation,
    )


@router.get("/portfolio/{portfolio_id}/frontier", response_model=FrontierResponse)
async def get_frontier(portfolio_id: str, session: AsyncSession = _DB_SESSION) -> FrontierResponse:
    """The frontier points saved with the portfolio (§4.4)."""
    await _require_portfolio(session, portfolio_id)
    metrics = await session.get(PortfolioMetrics, portfolio_id)
    points = (metrics.binding_constraints_json or {}).get("frontier") if metrics else None
    return FrontierResponse(portfolio_id=portfolio_id, points=points)
