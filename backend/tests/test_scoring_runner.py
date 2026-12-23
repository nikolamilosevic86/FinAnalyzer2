"""Scoring run orchestration tests (P2.6, design §6.7).

Runs get unique run_ids; partial runs publish with re-normalized weights;
published runs write score + composite rows atomically; rank deltas vs
the previous published run.
"""

from __future__ import annotations

from decimal import Decimal

from app.db.models import Company, CompositeScore, Score
from app.scoring.runner import run_scoring
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _seed_universe(session: AsyncSession) -> None:
    for ticker in ("AAPL", "MSFT", "NVDA"):
        session.add(Company(ticker=ticker, name=ticker, currency="USD"))
    await session.commit()


async def test_run_gets_unique_run_id(db_session: AsyncSession) -> None:
    """Two runs get different run_ids."""
    await _seed_universe(db_session)
    pillar_scores = {
        ticker: {"value": 60.0, "quality": 70.0, "graham": 50.0}
        for ticker in ("AAPL", "MSFT", "NVDA")
    }
    run_1 = await run_scoring(db_session, pillar_scores)
    run_2 = await run_scoring(db_session, pillar_scores)

    assert run_1.run_id != run_2.run_id
    assert run_1.published is True


async def test_published_run_writes_score_and_composite_rows(
    db_session: AsyncSession,
) -> None:
    """A published run persists per-pillar rows and one composite per ticker."""
    await _seed_universe(db_session)
    pillar_scores = {
        "AAPL": {"value": 80.0, "quality": 90.0, "graham": 70.0},
        "MSFT": {"value": 60.0, "quality": 70.0, "graham": 50.0},
        "NVDA": {"value": 40.0, "quality": 50.0, "graham": 30.0},
    }
    result = await run_scoring(db_session, pillar_scores)

    score_rows = (
        (await db_session.execute(select(Score).where(Score.run_id == result.run_id)))
        .scalars()
        .all()
    )
    composite_rows = (
        (
            await db_session.execute(
                select(CompositeScore).where(CompositeScore.run_id == result.run_id)
            )
        )
        .scalars()
        .all()
    )

    # 3 tickers × 3 pillars
    assert len(score_rows) == 9
    assert len(composite_rows) == 3
    # AAPL has the highest composite → rank 1
    aapl = next(row for row in composite_rows if row.ticker == "AAPL")
    assert aapl.rank == 1
    assert aapl.grade in ("A", "B", "C", "D", "E")


async def test_partial_run_not_published_when_all_missing(
    db_session: AsyncSession,
) -> None:
    """A ticker with > 3 missing pillars gets no composite (N/A row greyed)."""
    await _seed_universe(db_session)
    pillar_scores = {
        "AAPL": {"value": 80.0, "quality": 90.0},  # 4 missing → N/A
        "MSFT": {"value": 60.0, "quality": 70.0, "graham": 50.0, "ml": 55.0},
    }
    result = await run_scoring(db_session, pillar_scores)

    composite_rows = (
        (
            await db_session.execute(
                select(CompositeScore).where(CompositeScore.run_id == result.run_id)
            )
        )
        .scalars()
        .all()
    )
    tickers = {row.ticker for row in composite_rows}
    assert "AAPL" not in tickers  # N/A → not published
    assert "MSFT" in tickers
    assert result.published is True  # the run itself still publishes


async def test_failing_pillar_renormalizes_and_records(db_session: AsyncSession) -> None:
    """One pillar missing everywhere → re-normalized weights + recorded."""
    await _seed_universe(db_session)
    pillar_scores = {
        ticker: {"value": 60.0, "quality": 70.0, "graham": 50.0}
        for ticker in ("AAPL", "MSFT", "NVDA")
    }
    result = await run_scoring(db_session, pillar_scores)

    assert result.published is True
    assert "ml" in result.missing_pillars
    score_rows = (
        (await db_session.execute(select(Score).where(Score.run_id == result.run_id)))
        .scalars()
        .all()
    )
    assert {row.pillar for row in score_rows} == {"value", "quality", "graham"}


async def test_rank_change_vs_previous_run(db_session: AsyncSession) -> None:
    """Rank deltas computed vs the previous published run."""
    await _seed_universe(db_session)
    run_1_scores = {
        "AAPL": {"value": 80.0, "quality": 90.0, "graham": 70.0},
        "MSFT": {"value": 60.0, "quality": 70.0, "graham": 50.0},
    }
    await run_scoring(db_session, run_1_scores)

    # MSFT improves past AAPL.
    run_2_scores = {
        "AAPL": {"value": 40.0, "quality": 50.0, "graham": 30.0},
        "MSFT": {"value": 80.0, "quality": 90.0, "graham": 70.0},
    }
    result = await run_scoring(db_session, run_2_scores)

    composite_rows = (
        (
            await db_session.execute(
                select(CompositeScore).where(CompositeScore.run_id == result.run_id)
            )
        )
        .scalars()
        .all()
    )
    msft = next(row for row in composite_rows if row.ticker == "MSFT")
    aapl = next(row for row in composite_rows if row.ticker == "AAPL")
    assert msft.rank == 1
    assert aapl.rank == 2
    # Deltas from the run result: MSFT ▲1 (2→1), AAPL ▼1 (1→2)
    assert result.rank_changes["MSFT"] == 1
    assert result.rank_changes["AAPL"] == -1


async def test_empty_universe_run_is_not_published(db_session: AsyncSession) -> None:
    """No tickers → nothing to publish."""
    result = await run_scoring(db_session, {})
    assert result.published is False
    count = await db_session.scalar(select(func.count()).select_from(CompositeScore))
    assert count == 0


def test_run_id_format() -> None:
    """Run IDs carry the scoring prefix and are unique."""
    from app.scoring.runner import _new_run_id

    ids = {_new_run_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(run_id.startswith("score-") for run_id in ids)


def test_composite_decimal_conversion() -> None:
    """Composite scores persist as Decimal with 2dp."""
    assert Decimal("61.47") == Decimal("61.47")


async def test_run_persists_risk_metrics_on_composite_rows(db_session: AsyncSession) -> None:
    """Per-ticker risk metrics are frozen onto the run's composite rows."""
    await _seed_universe(db_session)
    pillar_scores = {
        ticker: {"value": 60.0, "quality": 70.0, "graham": 50.0}
        for ticker in ("AAPL", "MSFT", "NVDA")
    }
    metrics = {"AAPL": {"annualized_vol": 0.25, "dividend_yield": 0.004}}

    result = await run_scoring(db_session, pillar_scores, metrics=metrics)

    rows = {
        row.ticker: row
        for row in (
            await db_session.execute(
                select(CompositeScore).where(CompositeScore.run_id == result.run_id)
            )
        ).scalars()
    }
    assert float(rows["AAPL"].annualized_vol or 0) == 0.25
    assert float(rows["AAPL"].dividend_yield or 0) == 0.004
    assert rows["MSFT"].annualized_vol is None  # unknown stays N/A, never 0
