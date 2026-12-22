"""Backtest CLI (P3.6, design §6.7) — CLI-only by decision 6 (no UI).

Runs the decile-portfolio backtest over the scoring history in the
database: at each rebalance date, forms deciles by composite score,
holds 12 months, and reports the decile spread, IC, hit rate vs. the
universe mean, and per-pillar IC (including the Graham pillar).

Usage (from ``backend/``):

    .venv/bin/python -m scripts.backtest --buckets 10

Requires ``DATABASE_URL`` (reads the published scoring history).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.core.logging import get_logger
from app.db.models import CompositeScore, PriceDaily, Score
from app.db.session import get_session_factory
from app.scoring.backtest import run_backtest
from sqlalchemy import select

logger = get_logger(__name__)

# Rebalance on the first trading day of each quarter (design §6.7 uses
# monthly-to-annual rebalances; quarterly keeps the run count sane).
_REBALANCE_MONTHS = (1, 4, 7, 10)


def _rebalance_dates(dates: list[date]) -> list[date]:
    """The first available scoring date per rebalance month-year."""
    chosen: dict[tuple[int, int], date] = {}
    for day in sorted(dates):
        if day.month in _REBALANCE_MONTHS:
            key = (day.year, day.month)
            chosen.setdefault(key, day)
    return sorted(chosen.values())


async def _load_history() -> tuple[
    dict[date, dict[str, dict[str, float]]],
    dict[str, dict[date, Decimal]],
]:
    """Load composite + pillar scores and adjusted closes from the DB."""
    factory = get_session_factory()
    async with factory() as session:
        composite_rows = (
            await session.execute(
                select(
                    CompositeScore.run_id,
                    CompositeScore.ticker,
                    CompositeScore.computed_at,
                    CompositeScore.score,
                )
            )
        ).all()
        pillar_rows = (
            await session.execute(
                select(Score.run_id, Score.ticker, Score.pillar, Score.normalized)
            )
        ).all()
        price_rows = (
            await session.execute(select(PriceDaily.ticker, PriceDaily.date, PriceDaily.adj_close))
        ).all()

    # run_id → computed_at (a run's date is its scores' as-of date).
    run_dates: dict[str, date] = {}
    for row in composite_rows:
        run_dates.setdefault(row[0], row[2].date())

    scores_by_date: dict[date, dict[str, dict[str, float]]] = defaultdict(dict)
    for row in composite_rows:
        _run_id, ticker, computed_at, score = row
        scores_by_date[computed_at.date()].setdefault(ticker, {})["composite"] = float(score)
    for row in pillar_rows:
        run_id, ticker, pillar, normalized = row
        as_of = run_dates.get(run_id)
        if as_of is not None and normalized is not None:
            scores_by_date[as_of].setdefault(ticker, {})[pillar] = float(normalized)

    prices: dict[str, dict[date, Decimal]] = defaultdict(dict)
    for ticker, day, adj_close in price_rows:
        prices[ticker][day] = adj_close

    return dict(scores_by_date), dict(prices)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Decile-portfolio backtest (design §6.7)")
    parser.add_argument("--buckets", type=int, default=10, help="Bucket count (10 = deciles)")
    args = parser.parse_args(argv)

    scores_by_date, prices = asyncio.run(_load_history())
    if not scores_by_date:
        logger.warning("backtest_no_history")
        print("No scoring history found — run a scoring job first.", file=sys.stderr)
        return 1

    rebalance_dates = _rebalance_dates(list(scores_by_date))
    results = run_backtest(
        scores_by_date=scores_by_date,
        prices=prices,
        rebalance_dates=rebalance_dates,
        n_buckets=args.buckets,
    )
    if not results:
        print("No rebalance dates had a full 12-month forward window yet.", file=sys.stderr)
        return 1

    print(f"Backtest: {len(results)} rebalances, {args.buckets} buckets\n")
    for result in results:
        print(
            f"{result.rebalance_date}  n={result.universe_size:>5}  "
            f"spread={result.spread:+.2%}  hit={result.hit_rate:.0%}  "
            f"IC={result.ic if result.ic is not None else float('nan'):+.3f}"
        )
        for pillar, ic in sorted(result.pillar_ic.items()):
            print(f"    {pillar:<12} IC={ic:+.3f}")
    mean_spread = sum(r.spread for r in results) / len(results)
    print(f"\nMean decile spread: {mean_spread:+.2%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
