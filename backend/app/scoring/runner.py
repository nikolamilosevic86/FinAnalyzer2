"""Scoring run orchestration & publishing (P2.6, design §6.7).

One run: compute available pillars → aggregate → publish atomically.
Every run gets a unique ``run_id``; rank deltas (▲/▼) are computed against
the previous published run. A run publishes even when some pillars are
missing (weights re-normalize); a ticker with > 3 missing pillars gets no
composite row (N/A, greyed in the UI).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import CompositeScore, Score
from app.scoring.aggregate import WeightPreset, aggregate, grade_for

logger = get_logger(__name__)


def _new_run_id() -> str:
    """A unique run id with the scoring prefix."""
    return f"score-{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class RunResult:
    """Outcome of one scoring run."""

    run_id: str
    published: bool
    scored: list[str] = field(default_factory=list)
    na: list[str] = field(default_factory=list)
    missing_pillars: list[str] = field(default_factory=list)
    # Ticker → ▲/▼ delta vs the previous published run (positive = improved).
    rank_changes: dict[str, int | None] = field(default_factory=dict)


async def run_scoring(
    session: AsyncSession,
    pillar_scores: dict[str, dict[str, float | None]],
    *,
    preset: WeightPreset = WeightPreset.BALANCED,
    metrics: dict[str, dict[str, Any]] | None = None,
) -> RunResult:
    """Compute and publish one scoring run.

    Args:
        session: Active async database session.
        pillar_scores: Ticker → pillar → normalized 0–100 score (None or
            absent = missing pillar).
        preset: The weight preset.
        metrics: Optional ticker → display metrics (``annualized_vol``,
            ``dividend_yield``; decimal fractions) frozen onto the run's
            composite rows. Absent/None values stay NULL (N/A).

    Returns:
        A :class:`RunResult`; ``published`` is False only when there is
        nothing to score.
    """
    if not pillar_scores:
        return RunResult(run_id=_new_run_id(), published=False)

    run_id = _new_run_id()
    computed_at = datetime.now(tz=UTC)

    # Aggregate per ticker first (in memory), then write atomically.
    aggregates: dict[str, Any] = {}
    missing_pillars: set[str] = set()
    for ticker, scores in pillar_scores.items():
        result = aggregate(scores, preset=preset)
        aggregates[ticker] = result
        missing_pillars.update(result.missing)

    scored = [ticker for ticker, result in aggregates.items() if not result.is_na]
    if not scored:
        logger.warning("scoring_run_empty", run_id=run_id)
        return RunResult(
            run_id=run_id,
            published=False,
            na=sorted(aggregates),
            missing_pillars=sorted(missing_pillars),
        )

    # Rank by composite score (desc); ties broken by ticker for stability.
    ranked = sorted(
        scored,
        key=lambda ticker: (
            -(aggregates[ticker].score or 0.0),
            ticker,
        ),
    )

    # Previous published run's ranks for the ▲/▼ deltas.
    previous_ranks = await _previous_ranks(session, exclude_run_id=run_id)

    rows_score: list[Score] = []
    rows_composite: list[CompositeScore] = []
    rank_changes: dict[str, int | None] = {}
    for position, ticker in enumerate(ranked, start=1):
        result = aggregates[ticker]
        for pillar, value in pillar_scores[ticker].items():
            if value is None:
                continue
            rows_score.append(
                Score(
                    ticker=ticker,
                    run_id=run_id,
                    pillar=pillar,
                    normalized=Decimal(str(round(float(value), 2))),
                    weight=Decimal(str(preset.weights.get(pillar, 0.0))),
                    rank=position,
                )
            )
        previous = previous_ranks.get(ticker)
        rank_changes[ticker] = _rank_delta(previous, position)
        ticker_metrics = (metrics or {}).get(ticker, {})
        rows_composite.append(
            CompositeScore(
                ticker=ticker,
                run_id=run_id,
                score=Decimal(str(result.score)),
                grade=grade_for(Decimal(str(result.score))) or "E",
                rank=position,
                computed_at=computed_at,
                annualized_vol=_decimal_or_none(ticker_metrics.get("annualized_vol")),
                dividend_yield=_decimal_or_none(ticker_metrics.get("dividend_yield")),
            )
        )

    session.add_all(rows_score)
    session.add_all(rows_composite)
    await session.commit()

    na = sorted(ticker for ticker, result in aggregates.items() if result.is_na)
    logger.info(
        "scoring_run_published",
        run_id=run_id,
        scored=len(scored),
        na=len(na),
        missing_pillars=sorted(missing_pillars),
    )
    return RunResult(
        run_id=run_id,
        published=True,
        scored=scored,
        na=na,
        missing_pillars=sorted(missing_pillars),
        rank_changes=rank_changes,
    )


def _decimal_or_none(value: Any) -> Decimal | None:
    """A finite metric as Decimal (rounded to 6 places); None stays None."""
    if not isinstance(value, int | float) or isinstance(value, bool) or value != value:
        return None
    return Decimal(str(round(float(value), 6)))


def _rank_delta(previous_rank: int | None, current_rank: int) -> int | None:
    """▲/▼ delta: positive = improved (rank number decreased)."""
    if previous_rank is None:
        return None
    return previous_rank - current_rank


async def _previous_ranks(session: AsyncSession, *, exclude_run_id: str) -> dict[str, int]:
    """Ticker → rank from the most recent published run before this one."""
    latest = (
        await session.execute(
            select(CompositeScore.run_id)
            .where(CompositeScore.run_id != exclude_run_id)
            .order_by(CompositeScore.computed_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if latest is None:
        return {}
    rows = (
        await session.execute(
            select(CompositeScore.ticker, CompositeScore.rank).where(
                CompositeScore.run_id == latest
            )
        )
    ).all()
    return dict(rows)
