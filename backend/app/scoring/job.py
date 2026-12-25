"""Scoring-run job (design §5.3 job 7): stored inputs → published run.

Loads the latest stored inputs for every active ticker (prices,
fundamentals snapshot, annual statements, analyst snapshots, scored news,
model outputs, AAA yield), computes the six pillars with
:func:`app.scoring.pipeline.compute_pillar_scores`, publishes the run via
:func:`app.scoring.runner.run_scoring`, and upserts the Graham valuations
(``valuation_graham``) so the company page shows the raw inputs (§6.6).

Scheduled after the nightly syncs; also triggerable via
``POST /admin/refresh?scope=scoring``.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import (
    AnalystData,
    BondYield,
    Company,
    FundamentalsSnapshot,
    ModelOutput,
    NewsItem,
    NewsSentiment,
    PriceDaily,
    Statement,
    ValuationGraham,
)
from app.indicators import PricePoint, annualized_volatility
from app.ml.settings import load_gate_state
from app.scoring.pipeline import AnalystInputs, TickerInputs, compute_pillar_scores
from app.scoring.runner import run_scoring

logger = get_logger(__name__)

# Price history loaded per ticker: one year (+ buffer) for 1y volatility.
_PRICE_LOOKBACK_DAYS = 400
# News window for the sentiment pillar (30-day momentum band + buffer).
_NEWS_LOOKBACK_DAYS = 60
# Analyst snapshots used for the 3-month revision trend (newest first).
_ANALYST_HISTORY_DAYS = 120
_GRAHAM_SOURCE = "scoring"


async def _active_companies(session: AsyncSession) -> list[Company]:
    rows = await session.execute(select(Company).where(Company.active.is_(True)))
    return list(rows.scalars())


async def _price_series(session: AsyncSession, since: date) -> dict[str, list[PricePoint]]:
    rows = await session.execute(
        select(PriceDaily.ticker, PriceDaily.date, PriceDaily.adj_close, PriceDaily.close)
        .where(PriceDaily.date >= since)
        .order_by(PriceDaily.ticker, PriceDaily.date)
    )
    series: dict[str, list[PricePoint]] = defaultdict(list)
    for ticker, day, adj_close, close in rows:
        value = adj_close if adj_close is not None else close
        if value is not None:
            series[ticker].append((day, Decimal(value)))
    return series


async def _latest_fundamentals(session: AsyncSession) -> dict[str, dict[str, Any]]:
    latest = (
        select(FundamentalsSnapshot.ticker, func.max(FundamentalsSnapshot.as_of).label("as_of"))
        .group_by(FundamentalsSnapshot.ticker)
        .subquery()
    )
    rows = await session.execute(
        select(FundamentalsSnapshot.ticker, FundamentalsSnapshot.json_payload).join(
            latest,
            (FundamentalsSnapshot.ticker == latest.c.ticker)
            & (FundamentalsSnapshot.as_of == latest.c.as_of),
        )
    )
    return {ticker: dict(payload or {}) for ticker, payload in rows}


async def _annual_statements(session: AsyncSession) -> dict[str, dict[str, dict[str, Any]]]:
    """Ticker → concept → {current, prior} from the two latest periods."""
    rows = await session.execute(
        select(Statement.ticker, Statement.period, Statement.json_payload).order_by(
            Statement.ticker, Statement.period_end.desc()
        )
    )
    by_ticker: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for ticker, period, payload in rows:
        values = (payload or {}).get("values")
        if isinstance(values, dict):
            by_ticker[ticker].setdefault(period, {}).update(values)
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for ticker, periods in by_ticker.items():
        ordered = sorted(periods, reverse=True)
        current = periods[ordered[0]]
        prior = periods[ordered[1]] if len(ordered) > 1 else {}
        result[ticker] = {
            concept: {"current": value, "prior": prior.get(concept)}
            for concept, value in current.items()
        }
    return result


_DAYS_PER_MONTH_SLOT = 30

# Yahoo/yfinance sector names → GICS (US names get GICS from the S&P 500 list), so
# peer groups and sector metric subsets (banks, REITs) line up across sources.
_GICS_ALIASES: dict[str, str] = {
    "Financial Services": "Financials",
    "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples",
    "Technology": "Information Technology",
    "Basic Materials": "Materials",
    "Healthcare": "Health Care",
}


def gics_sector(sector: str | None) -> str | None:
    """A provider sector name mapped to its GICS sector name (unchanged if already GICS)."""
    if sector is None:
        return None
    return _GICS_ALIASES.get(sector, sector)


async def _analyst_inputs(session: AsyncSession, since: date) -> dict[str, AnalystInputs]:
    rows = await session.execute(
        select(AnalystData)
        .where(AnalystData.as_of >= since)
        .order_by(AnalystData.ticker, AnalystData.as_of.desc())
    )
    result: dict[str, AnalystInputs] = {}
    # Newest snapshot date per ticker, and the snapshot already taken per month slot.
    newest: dict[str, date] = {}
    taken: dict[str, set[int]] = {}
    for row in rows.scalars():
        inputs = result.setdefault(row.ticker, AnalystInputs())
        if row.ticker not in newest:
            newest[row.ticker] = row.as_of
            inputs.mean_target = float(row.mean_target) if row.mean_target is not None else None
            inputs.analyst_count = row.analyst_count
        if not isinstance(row.distribution_json, dict):
            continue
        # The revision trend expects newest-first *monthly* snapshots, but the sync
        # writes one row per day: keep the newest row of each 30-day slot back from
        # the latest snapshot (slot 3 ≈ three months ago).
        slot = (newest[row.ticker] - row.as_of).days // _DAYS_PER_MONTH_SLOT
        if slot in taken.setdefault(row.ticker, set()):
            continue
        taken[row.ticker].add(slot)
        inputs.distribution_history.append(
            {k: int(v) for k, v in row.distribution_json.items() if isinstance(v, int)}
        )
    return result


async def _sentiment_items(session: AsyncSession, since: datetime) -> dict[str, list[Any]]:
    rows = await session.execute(
        select(
            NewsItem.ticker,
            NewsItem.published_at,
            NewsSentiment.doc_score,
            NewsSentiment.aspects_json,
        )
        .join(NewsSentiment, NewsItem.news_id == NewsSentiment.news_id)
        .where(NewsItem.published_at >= since)
    )
    items: dict[str, list[Any]] = defaultdict(list)
    for ticker, published_at, doc_score, aspects in rows:
        aware = published_at if published_at.tzinfo else published_at.replace(tzinfo=UTC)
        items[ticker].append(
            {
                "published_at": aware,
                "doc_score": float(doc_score),
                "aspects": (aspects or {}).get("aspects", []),
            }
        )
    return items


async def _ml_probabilities(session: AsyncSession) -> dict[str, dict[str, float]]:
    """Ticker → model → latest stored probability (empty when the model is not in use)."""
    if not (await load_gate_state(session)).in_use:
        return {}
    rows = await session.execute(
        select(
            ModelOutput.ticker,
            ModelOutput.model_name,
            ModelOutput.model_version,
            ModelOutput.probability,
        ).order_by(ModelOutput.run_at.desc())
    )
    # Only the newest version of each model counts: a ticker the latest training could
    # not score must not keep an older (possibly gate-failing) model's prediction.
    newest_version: dict[str, str] = {}
    result: dict[str, dict[str, float]] = defaultdict(dict)
    for ticker, model, version, probability in rows:
        if newest_version.setdefault(model, version) != version:
            continue
        if probability is not None:
            result[ticker].setdefault(model, float(probability))
    return result


async def _latest_bond_yield(session: AsyncSession) -> float | None:
    value = await session.scalar(
        select(BondYield.value).where(BondYield.series == "AAA").order_by(BondYield.date.desc())
    )
    return float(value) if value is not None else None


async def _upsert_graham(
    session: AsyncSession, valuations: dict[str, dict[str, Any]], as_of: date
) -> None:
    existing = {
        row.ticker: row
        for row in (
            await session.execute(select(ValuationGraham).where(ValuationGraham.as_of == as_of))
        ).scalars()
    }
    for ticker, detail in valuations.items():
        row = existing.get(ticker) or ValuationGraham(
            ticker=ticker, as_of=as_of, source=_GRAHAM_SOURCE
        )
        row.eps = Decimal(str(detail["eps"]))
        row.growth_g = Decimal(str(detail["growth_g"]))
        row.bond_yield_y = Decimal(str(detail["bond_yield_y"]))
        row.intrinsic_v = Decimal(str(detail["intrinsic_v"]))
        row.price = Decimal(str(round(detail["price"], 4)))
        row.margin_of_safety = Decimal(str(detail["mos"]))
        if ticker not in existing:
            session.add(row)
    await session.commit()


async def scoring_run_job(session: AsyncSession) -> dict[str, Any]:
    """Compute all pillars from stored inputs and publish one scoring run.

    Args:
        session: Active async database session.

    Returns:
        Audit detail for ``refresh_log``: run id, published flag, scored /
        N/A counts and the pillars missing universe-wide.
    """
    now = datetime.now(tz=UTC)
    today = now.date()
    companies = await _active_companies(session)
    prices = await _price_series(session, today - timedelta(days=_PRICE_LOOKBACK_DAYS))
    fundamentals = await _latest_fundamentals(session)
    statements = await _annual_statements(session)
    analysts = await _analyst_inputs(session, today - timedelta(days=_ANALYST_HISTORY_DAYS))
    news = await _sentiment_items(session, now - timedelta(days=_NEWS_LOOKBACK_DAYS))
    ml = await _ml_probabilities(session)
    bond_yield = await _latest_bond_yield(session)

    universe: list[TickerInputs] = []
    for company in companies:
        series = prices.get(company.ticker, [])
        snapshot = fundamentals.get(company.ticker, {})
        raw_sector = company.sector or snapshot.get("sector")
        sector = gics_sector(raw_sector) if isinstance(raw_sector, str) else None
        universe.append(
            TickerInputs(
                ticker=company.ticker,
                sector=sector,
                currency=company.currency,
                fundamentals=snapshot,
                price=float(series[-1][1]) if series else None,
                statements=statements.get(company.ticker, {}),
                sentiment_items=news.get(company.ticker, []),
                analyst=analysts.get(company.ticker),
                ml_probabilities=ml.get(company.ticker, {}),
                volatility=annualized_volatility(series),
            )
        )

    computed = compute_pillar_scores(universe, bond_yield_y=bond_yield, as_of=now)
    result = await run_scoring(session, computed.pillar_scores, metrics=computed.metrics)
    if result.published:
        await _upsert_graham(session, computed.graham, today)
    logger.info(
        "scoring_job_finished",
        run_id=result.run_id,
        published=result.published,
        scored=len(result.scored),
        na=len(result.na),
    )
    return {
        "run_id": result.run_id,
        "published": result.published,
        "scored": len(result.scored),
        "na": len(result.na),
        "missing_pillars": result.missing_pillars,
    }
