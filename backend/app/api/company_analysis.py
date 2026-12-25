"""Score breakdown + analysis endpoints (P5.3, design §7.2, §4.3.3).

- ``GET /company/{ticker}/score-breakdown`` — all six pillars in canonical
  order with normalized score, weight, and **raw inputs** (every number
  traceable — §4.3.3), including per-model versions, probabilities, and
  SHAP contributions for the ML pillar.
- ``GET /company/{ticker}/analysis`` — the structured payload for the
  short-term tab (upcoming earnings catalysts + sentiment snapshot) and
  the long-term tab (model votes + composite summary). The narrative
  text lands in P6.

Unknown/inactive tickers → 404 with a generic message; missing data is
N/A with a reason — never 0 (§4.3 data-gap rules).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.company import _require_company
from app.api.deps import get_db_session
from app.api.ranking import _previous_run_ranks
from app.db.models import (
    AnalystData,
    CompositeScore,
    EarningsCalendar,
    FundamentalsSnapshot,
    ModelOutput,
    NewsItem,
    NewsSentiment,
    Score,
    Statement,
    ValuationGraham,
)
from app.nlp.aggregate import aggregate_company_sentiment
from app.scoring.pillars.quality import compute_f_score

router = APIRouter(prefix="/api/v1")
# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)

# Canonical pillar order (design §6.7).
PILLAR_ORDER: tuple[str, ...] = ("ml", "value", "quality", "graham", "sentiment", "analysts")


class CompositeSummary(BaseModel):
    """The composite score of one run."""

    score: float = Field(description="Composite score 0–100")
    grade: str = Field(description="Letter grade A–E")
    rank: int = Field(description="Rank in the run")
    rank_change: int | None = Field(
        default=None,
        description="▲/▼ vs previous published run (positive = improved); None = first run",
    )
    run_id: str = Field(description="The scoring run")
    computed_at: str = Field(description="Run timestamp (ISO 8601)")


class PillarBreakdown(BaseModel):
    """One pillar's score with its raw inputs (§4.3.3)."""

    pillar: str = Field(description="Pillar name")
    normalized: float | None = Field(default=None, description="Normalized 0–100 score")
    weight: float | None = Field(default=None, description="Preset weight in the composite")
    inputs: dict[str, Any] | None = Field(default=None, description="Raw inputs behind the score")
    reason: str | None = Field(
        default=None, description="Why the pillar is N/A (§4.3 data-gap rules)"
    )


class ScoreBreakdownResponse(BaseModel):
    """Response of ``GET /company/{ticker}/score-breakdown``."""

    ticker: str = Field(description="The requested ticker")
    run_id: str | None = Field(default=None, description="Latest scoring run (None = none)")
    composite: CompositeSummary | None = Field(
        default=None, description="Composite summary (None when never scored)"
    )
    pillars: list[PillarBreakdown] = Field(description="All six pillars, canonical order")


class EarningsEvent(BaseModel):
    """One upcoming earnings event."""

    earnings_date: str = Field(description="Event date (ISO)")
    eps_estimate: float | None = Field(default=None, description="Consensus EPS estimate")
    revenue_estimate: float | None = Field(default=None, description="Consensus revenue")
    hour: str | None = Field(default=None, description="bmo | amc | dmh")


class SentimentSnapshot(BaseModel):
    """Current sentiment state (design §6.4 inputs)."""

    recency_weighted: float = Field(description="Recency-weighted mean sentiment [−1, +1]")
    momentum: float | None = Field(default=None, description="7d mean − prior-band mean")
    risk_flag: bool = Field(description="Litigation/regulatory negative present")
    low_coverage: bool = Field(description="Too few recent items for a real signal")
    pillar_score: float = Field(description="Sentiment pillar score 0–100")
    coverage_count: int = Field(description="Scored articles in the aggregation window")


class ShortTermAnalysis(BaseModel):
    """Structured payload for the short-term tab."""

    upcoming_earnings: list[EarningsEvent] = Field(
        description="Future earnings events, soonest first"
    )
    sentiment_snapshot: SentimentSnapshot = Field(
        description="Current sentiment state (neutral when no news)"
    )


class ModelVote(BaseModel):
    """One ML model's vote for this ticker."""

    model_name: str = Field(description="Model name")
    model_version: str = Field(description="Registered model version")
    probability: float | None = Field(default=None, description="P(up ≥10% in 1y)")
    label: str | None = Field(default=None, description="BUY | HOLD | AVOID")


class LongTermAnalysis(BaseModel):
    """Structured payload for the long-term tab."""

    model_votes: list[ModelVote] = Field(description="Per-model votes with provenance")
    composite: CompositeSummary | None = Field(
        default=None, description="Composite summary (None when never scored)"
    )
    pillar_scores: dict[str, float] = Field(description="Pillar → normalized score")


class AnalysisResponse(BaseModel):
    """Response of ``GET /company/{ticker}/analysis``."""

    ticker: str = Field(description="The requested ticker")
    short_term: ShortTermAnalysis = Field(description="Short-term catalysts")
    long_term: LongTermAnalysis = Field(description="Long-term model view")


def _float_or_none(value: Any) -> float | None:
    """Coerce a numeric DB value to float; None otherwise."""
    return float(value) if value is not None else None


def _rank_change_for(previous_ranks: dict[str, int], composite: CompositeScore) -> int | None:
    """▲/▼ delta vs the previous published run (positive = improved)."""
    previous = previous_ranks.get(composite.ticker)
    if previous is None:
        return None
    return previous - composite.rank


async def _latest_composite(
    session: AsyncSession, ticker: str
) -> tuple[CompositeScore | None, dict[str, Score]]:
    """The ticker's latest composite row and its pillar rows, keyed by pillar."""
    composite = (
        await session.execute(
            select(CompositeScore)
            .where(CompositeScore.ticker == ticker)
            .order_by(CompositeScore.computed_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if composite is None:
        return None, {}
    rows = (
        await session.execute(
            select(Score).where(Score.ticker == ticker, Score.run_id == composite.run_id)
        )
    ).scalars()
    return composite, {row.pillar: row for row in rows}


async def _ml_inputs(session: AsyncSession, ticker: str) -> dict[str, Any] | None:
    """Per-model votes with versions and SHAP contributions (latest run)."""
    rows = (
        await session.execute(
            select(ModelOutput)
            .where(ModelOutput.ticker == ticker)
            .order_by(ModelOutput.run_at.desc())
        )
    ).scalars()
    latest_by_model: dict[str, ModelOutput] = {}
    for row in rows:
        latest_by_model.setdefault(row.model_name, row)
    if not latest_by_model:
        return None
    models = [
        {
            "model_name": row.model_name,
            "model_version": row.model_version,
            "probability": _float_or_none(row.probability),
            "label": row.label,
            "shap_top5": (row.features_json or {}).get("shap_top5", []),
        }
        for row in latest_by_model.values()
    ]
    return {"models": models}


async def _value_inputs(session: AsyncSession, ticker: str) -> dict[str, Any] | None:
    """The valuation metrics from the latest fundamentals snapshot."""
    snapshot = (
        await session.execute(
            select(FundamentalsSnapshot)
            .where(FundamentalsSnapshot.ticker == ticker)
            .order_by(FundamentalsSnapshot.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if snapshot is None:
        return None
    payload = snapshot.json_payload
    inputs: dict[str, Any] = {
        key: payload[key]
        for key in ("pe_ratio", "forward_pe", "pb_ratio", "ps_ratio", "dividend_yield")
        if isinstance(payload.get(key), int | float)
    }
    inputs["as_of"] = snapshot.as_of.isoformat()
    return inputs


async def _statement_inputs(session: AsyncSession, ticker: str) -> dict[str, Any] | None:
    """F-Score criteria from the two most recent statement periods.

    Statement rows are one per (period, stmt_type) with all concepts
    grouped in ``json_payload["values"]`` (matching the table's unique
    constraint); the two most recent periods of the same fiscal-year
    cadence provide current + prior values.
    """
    rows = (
        await session.execute(
            select(Statement)
            .where(Statement.ticker == ticker)
            .order_by(Statement.period_end.desc())
        )
    ).scalars()
    by_period: dict[str, dict[str, Any]] = {}
    for row in rows:
        values = (row.json_payload or {}).get("values")
        if isinstance(values, dict):
            # Each row is one (period, stmt_type) with a flat concept map;
            # merge all rows of a period into one concept map.
            by_period.setdefault(row.period, {}).update(values)
    if not by_period:
        return None
    periods = sorted(by_period, reverse=True)
    current_values = by_period[periods[0]]
    prior_values = by_period[periods[1]] if len(periods) > 1 else {}
    statements = {
        concept: {"current": value, "prior": prior_values.get(concept)}
        for concept, value in current_values.items()
    }
    return compute_f_score(statements)


async def _graham_inputs(session: AsyncSession, ticker: str) -> dict[str, Any] | None:
    """The Graham valuation with every raw input (§6.6 contract)."""
    row = (
        await session.execute(
            select(ValuationGraham)
            .where(ValuationGraham.ticker == ticker)
            .order_by(ValuationGraham.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "eps": _float_or_none(row.eps),
        "growth_g": _float_or_none(row.growth_g),
        "bond_yield_y": _float_or_none(row.bond_yield_y),
        "intrinsic_v": _float_or_none(row.intrinsic_v),
        "price": _float_or_none(row.price),
        "margin_of_safety": _float_or_none(row.margin_of_safety),
    }


async def _sentiment_inputs(session: AsyncSession, ticker: str) -> dict[str, Any]:
    """The current sentiment aggregation (§6.4) — always computable."""
    rows = (
        await session.execute(
            select(NewsItem.published_at, NewsSentiment.doc_score, NewsSentiment.aspects_json)
            .join(NewsSentiment, NewsItem.news_id == NewsSentiment.news_id)
            .where(NewsItem.ticker == ticker)
            .order_by(NewsItem.published_at.asc())
        )
    ).all()
    items = []
    for published_at, doc_score, aspects in rows:
        aware = (
            published_at if published_at.tzinfo is not None else published_at.replace(tzinfo=UTC)
        )
        items.append(
            {
                "published_at": aware,
                "doc_score": float(doc_score),
                "aspects": (aspects or {}).get("aspects", []),
            }
        )
    agg = aggregate_company_sentiment(items, as_of=datetime.now(tz=UTC))
    return {
        "recency_weighted": agg.recency_weighted,
        "momentum": agg.momentum,
        "aspect_profile": agg.aspect_profile,
        "risk_flag": agg.risk_flag,
        "low_coverage": agg.low_coverage,
        "coverage_count": agg.coverage_count,
        "pillar_score": agg.pillar_score,
    }


async def _analyst_inputs(session: AsyncSession, ticker: str) -> dict[str, Any] | None:
    """The analyst consensus snapshot inputs (§6.5)."""
    row = (
        await session.execute(
            select(AnalystData)
            .where(AnalystData.ticker == ticker)
            .order_by(AnalystData.as_of.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "consensus": row.consensus,
        "mean_target": _float_or_none(row.mean_target),
        "low_target": _float_or_none(row.low_target),
        "high_target": _float_or_none(row.high_target),
        "analyst_count": row.analyst_count,
        "distribution": row.distribution_json or None,
    }


_INPUT_LOADERS = {
    "ml": _ml_inputs,
    "value": _value_inputs,
    "quality": _statement_inputs,
    "graham": _graham_inputs,
    "sentiment": _sentiment_inputs,
    "analysts": _analyst_inputs,
}


@router.get("/company/{ticker}/score-breakdown", response_model=ScoreBreakdownResponse)
async def company_score_breakdown(
    ticker: str, session: AsyncSession = _DB_SESSION
) -> ScoreBreakdownResponse:
    """All six pillars with raw inputs for one company (§4.3.3)."""
    ticker = ticker.upper()
    await _require_company(session, ticker)
    composite, score_rows = await _latest_composite(session, ticker)

    pillars: list[PillarBreakdown] = []
    for pillar in PILLAR_ORDER:
        score_row = score_rows.get(pillar)
        inputs = await _INPUT_LOADERS[pillar](session, ticker)
        if score_row is None:
            reason = (
                "no scoring run available" if composite is None else "pillar not scored in this run"
            )
            pillars.append(
                PillarBreakdown(pillar=pillar, normalized=None, weight=None, reason=reason)
            )
            continue
        pillars.append(
            PillarBreakdown(
                pillar=pillar,
                normalized=_float_or_none(score_row.normalized),
                weight=_float_or_none(score_row.weight),
                inputs=inputs,
            )
        )

    summary = (
        CompositeSummary(
            score=float(composite.score),
            grade=composite.grade,
            rank=composite.rank,
            rank_change=(
                _rank_change_for(
                    await _previous_run_ranks(session, exclude_run_id=composite.run_id),
                    composite,
                )
            ),
            run_id=composite.run_id,
            computed_at=composite.computed_at.isoformat(),
        )
        if composite is not None
        else None
    )
    return ScoreBreakdownResponse(
        ticker=ticker,
        run_id=composite.run_id if composite is not None else None,
        composite=summary,
        pillars=pillars,
    )


@router.get("/company/{ticker}/analysis", response_model=AnalysisResponse)
async def company_analysis(ticker: str, session: AsyncSession = _DB_SESSION) -> AnalysisResponse:
    """Structured short-term + long-term analysis payloads (§7.2)."""
    ticker = ticker.upper()
    await _require_company(session, ticker)

    today = date.today()
    events = (
        await session.execute(
            select(EarningsCalendar)
            .where(EarningsCalendar.ticker == ticker, EarningsCalendar.earnings_date >= today)
            .order_by(EarningsCalendar.earnings_date.asc())
        )
    ).scalars()
    upcoming = [
        EarningsEvent(
            earnings_date=event.earnings_date.isoformat(),
            eps_estimate=_float_or_none(event.eps_estimate),
            revenue_estimate=_float_or_none(event.revenue_estimate),
            hour=event.hour,
        )
        for event in events
    ]

    agg = await _sentiment_inputs(session, ticker)
    short_term = ShortTermAnalysis(
        upcoming_earnings=upcoming,
        sentiment_snapshot=SentimentSnapshot(
            recency_weighted=agg["recency_weighted"],
            momentum=agg["momentum"],
            risk_flag=agg["risk_flag"],
            low_coverage=agg["low_coverage"],
            pillar_score=agg["pillar_score"],
            coverage_count=agg["coverage_count"],
        ),
    )

    model_rows = (
        await session.execute(
            select(ModelOutput)
            .where(ModelOutput.ticker == ticker)
            .order_by(ModelOutput.run_at.desc())
        )
    ).scalars()
    latest_by_model: dict[str, ModelOutput] = {}
    for row in model_rows:
        latest_by_model.setdefault(row.model_name, row)
    votes = [
        ModelVote(
            model_name=row.model_name,
            model_version=row.model_version,
            probability=_float_or_none(row.probability),
            label=row.label,
        )
        for row in latest_by_model.values()
    ]

    composite, score_rows = await _latest_composite(session, ticker)
    summary = (
        CompositeSummary(
            score=float(composite.score),
            grade=composite.grade,
            rank=composite.rank,
            rank_change=(
                _rank_change_for(
                    await _previous_run_ranks(session, exclude_run_id=composite.run_id),
                    composite,
                )
            ),
            run_id=composite.run_id,
            computed_at=composite.computed_at.isoformat(),
        )
        if composite is not None
        else None
    )
    pillar_scores = {
        pillar: float(row.normalized)
        for pillar, row in score_rows.items()
        if row.normalized is not None
    }

    return AnalysisResponse(
        ticker=ticker,
        short_term=short_term,
        long_term=LongTermAnalysis(
            model_votes=votes, composite=summary, pillar_scores=pillar_scores
        ),
    )
