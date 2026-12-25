"""Portfolio optimization service (P6.4, design §4.4).

Bridges the DB (scored candidate pool, price history, FX rates) to the
P6.3 optimizer:

- **Candidate pool**: active companies with a composite score in the
  latest run, ranked by score.
- **μ blend**: the historical annualized mean, shrunk halfway toward the
  candidates' cross-sectional mean (sample means over ~1 year are mostly
  noise), blended 50/50 with the score-implied return (§4.4: score
  percentile mapped to a return range).
- **Liquidity floor**: median daily ADV converted to USD at the daily FX
  rate (§5.1.5) — EU names are not silently excluded by a USD-only
  floor.
- **Persistence**: the result lands in the ``portfolio*`` tables with
  params, weights, metrics, and binding constraints for reload.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Company, CompositeScore, FxRate, PriceDaily
from app.portfolio.covariance import ledoit_wolf_covariance
from app.portfolio.optimizer import (
    OptimizerParams,
    optimize_portfolio,
)
from app.portfolio.risk import risk_contributions

logger = get_logger(__name__)

# Design §4.4 validated ranges.
MIN_N_ASSETS = 5
MAX_N_ASSETS = 50
MIN_MAX_WEIGHT = 0.05
MAX_MAX_WEIGHT = 0.25
MAX_SECTOR_CAP = 0.50

# μ blend: score-implied return anchors (§4.4: score percentile mapped
# to a plausible long-horizon return band).
_SCORE_IMPLIED_MIN = 0.02
_SCORE_IMPLIED_MAX = 0.12

# Historical window for the covariance estimate.
_HISTORY_DAYS = 252
# Minimum stored bars for a name to enter the covariance, and the share of the pool's
# median history a name must cover.
_MIN_PRICE_DAYS = 20
_MIN_HISTORY_SHARE = 0.8
# Newest acceptable FX rate (days): covers weekends, holidays and the pre-sync hours.
_FX_MAX_AGE_DAYS = 5

# Default liquidity floor (USD, daily ADV).
DEFAULT_MIN_ADV_USD = 250_000


class CandidatePoolTooSmallError(ValueError):
    """The scored pool is smaller than the requested N (shortfall named)."""


@dataclass(frozen=True)
class PortfolioRequest:
    """A validated optimization request."""

    n_assets: int
    universe: str = "all"
    max_weight: float = 0.25
    sector_cap: float = 0.50
    min_weight: float = 0.02
    gamma: float = 2.5
    min_adv_usd: float = DEFAULT_MIN_ADV_USD
    include_frontier: bool = True


@dataclass(frozen=True)
class PortfolioResult:
    """The optimization outcome, ready for persistence."""

    portfolio_id: str
    weights: dict[str, float]
    metrics: dict[str, float]
    frontier: list[dict[str, Any]] | None
    explanation: str
    binding_constraints: list[str] | None = None
    dropped: list[str] = field(default_factory=list)
    fx_rates_used: dict[str, float] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    holdings: list[dict[str, Any]] = field(default_factory=list)
    correlation: dict[str, Any] = field(default_factory=dict)


def validate_request(raw: dict[str, Any]) -> PortfolioRequest:
    """Validate the request ranges (§4.4); raise ValueError on violation."""
    n_assets = int(raw.get("n_assets", 10))
    if not (MIN_N_ASSETS <= n_assets <= MAX_N_ASSETS):
        raise ValueError(
            f"n_assets must be between {MIN_N_ASSETS} and {MAX_N_ASSETS}, got {n_assets}"
        )
    max_weight = float(raw.get("max_weight", 0.25))
    if not (MIN_MAX_WEIGHT <= max_weight <= MAX_MAX_WEIGHT):
        raise ValueError(
            f"max_weight must be between {MIN_MAX_WEIGHT} and {MAX_MAX_WEIGHT}, got {max_weight}"
        )
    sector_cap = float(raw.get("sector_cap", 0.50))
    if not (0.0 < sector_cap <= MAX_SECTOR_CAP):
        raise ValueError(f"sector_cap must be between 0 and {MAX_SECTOR_CAP}, got {sector_cap}")
    return PortfolioRequest(
        n_assets=n_assets,
        universe=str(raw.get("universe", "all")),
        max_weight=max_weight,
        sector_cap=sector_cap,
        min_weight=float(raw.get("min_weight", 0.02)),
        gamma=float(raw.get("gamma", 2.5)),
        min_adv_usd=float(raw.get("min_adv_usd", DEFAULT_MIN_ADV_USD)),
        include_frontier=bool(raw.get("include_frontier", True)),
    )


def _score_implied_return(score: float) -> float:
    """Map a 0–100 composite score to a long-horizon return anchor (§4.4)."""
    span = _SCORE_IMPLIED_MAX - _SCORE_IMPLIED_MIN
    return _SCORE_IMPLIED_MIN + (max(0.0, min(100.0, score)) / 100.0) * span


async def _candidate_pool(
    session: AsyncSession, universe: str
) -> list[tuple[str, float, str | None]]:
    """The scored candidate pool: (ticker, score, sector), best first."""
    latest_run = await session.scalar(
        select(CompositeScore.run_id).order_by(CompositeScore.computed_at.desc()).limit(1)
    )
    if latest_run is None:
        return []
    query = (
        select(CompositeScore.ticker, CompositeScore.score, Company.sector)
        .join(Company, Company.ticker == CompositeScore.ticker)
        .where(
            CompositeScore.run_id == latest_run,
            Company.active.is_(True),
        )
        .order_by(CompositeScore.score.desc())
    )
    if universe == "europe":
        query = query.where((Company.is_eurostoxx50.is_(True)) | (Company.is_dax.is_(True)))
    elif universe == "sp500":
        query = query.where(Company.is_sp500.is_(True))
    rows = (await session.execute(query)).all()
    return [(ticker, float(score), sector) for ticker, score, sector in rows]


# Weight on each name's own sample mean; the rest goes to the cross-sectional mean.
_HIST_MEAN_SHRINK_WEIGHT = 0.5


def shrink_historical_mean(hist_mean: np.ndarray) -> np.ndarray:
    """Shrink annualized sample means toward their cross-sectional mean.

    Args:
        hist_mean: Per-name annualized mean return (decimal fraction).

    Returns:
        ``w · own + (1 − w) · cross-sectional mean`` with w = 0.5. The average is
        unchanged; extreme trailing winners and losers are pulled in.
    """
    if hist_mean.size == 0:
        return hist_mean
    grand = float(hist_mean.mean())
    shrunk: np.ndarray = (
        _HIST_MEAN_SHRINK_WEIGHT * hist_mean + (1 - _HIST_MEAN_SHRINK_WEIGHT) * grand
    )
    return shrunk


async def _fx_rates(session: AsyncSession, pairs: set[str]) -> dict[str, float]:
    """The latest FX rate per pair from the last few days (empty when none is recent).

    FX is synced once on weekday evenings, so before the sync and over weekends the
    newest rate is a few days old; older than :data:`_FX_MAX_AGE_DAYS` fails closed.
    """
    if not pairs:
        return {}
    cutoff = date.today() - timedelta(days=_FX_MAX_AGE_DAYS)
    rows = (
        await session.execute(
            select(FxRate.pair, FxRate.rate)
            .where(FxRate.pair.in_(pairs), FxRate.date >= cutoff)
            .order_by(FxRate.date.asc())
        )
    ).all()
    # Ascending order: the newest rate per pair overwrites older ones.
    return {pair: float(rate) for pair, rate in rows}


async def _price_matrix(session: AsyncSession, tickers: list[str]) -> tuple[np.ndarray, list[str]]:
    """The aligned adjusted-close return matrix for the pool."""
    cutoff = date.today() - timedelta(days=_HISTORY_DAYS * 2)
    rows = (
        await session.execute(
            select(PriceDaily.ticker, PriceDaily.date, PriceDaily.adj_close)
            .where(PriceDaily.ticker.in_(tickers), PriceDaily.date >= cutoff)
            .order_by(PriceDaily.date.asc())
        )
    ).all()
    by_ticker: dict[str, dict[date, float]] = {}
    for ticker, day, close in rows:
        by_ticker.setdefault(ticker, {})[day] = float(close)

    # A name needs most of the pool's typical history; otherwise one recent listing
    # would shrink every series to its few days (μ and Σ from ~20 returns).
    lengths = sorted(len(by_ticker.get(t, {})) for t in tickers)
    typical = lengths[len(lengths) // 2] if lengths else 0
    min_days = max(_MIN_PRICE_DAYS, int(typical * _MIN_HISTORY_SHARE))
    usable = [ticker for ticker in tickers if len(by_ticker.get(ticker, {})) >= min_days]
    if not usable:
        return np.empty((0, 0)), []

    # Align on the INTERSECTION of trading days, not the union: exchanges
    # have different holiday calendars (ASML trades on US holidays), so a
    # union makes every ticker "missing" some day and drops the whole pool.
    common_days: set[date] = set(by_ticker[usable[0]].keys())
    for ticker in usable[1:]:
        common_days &= by_ticker[ticker].keys()
    all_days = sorted(common_days)
    matrix: list[list[float]] = []
    kept: list[str] = []
    for ticker in usable:
        series = by_ticker[ticker]
        row = [series.get(day) for day in all_days]
        if any(price is None for price in row):
            continue  # only perfectly-aligned series enter the covariance
        kept.append(ticker)
        matrix.append([float(price) for price in row])  # type: ignore[arg-type]
    if not kept or len(all_days) < 2:
        return np.empty((0, 0)), []
    prices = np.array(matrix)
    returns = prices[:, 1:] / prices[:, :-1] - 1.0
    return returns, kept  # (assets, observations)


async def run_portfolio_optimization(session: AsyncSession, raw: dict[str, Any]) -> PortfolioResult:
    """Run the full optimization pipeline and return the persistable result.

    Raises:
        ValueError: On invalid request ranges.
        CandidatePoolTooSmallError: When the pool is smaller than N.
        InfeasibleConstraintsError: When the constraint set admits no
            solution (after the liquidity floor).
    """
    request = validate_request(raw)
    pool = await _candidate_pool(session, request.universe)
    if len(pool) < request.n_assets:
        raise CandidatePoolTooSmallError(
            f"candidate pool has {len(pool)} scored companies but {request.n_assets} "
            "were requested — lower n_assets or widen the universe"
        )

    pool = pool[: max(request.n_assets * 3, request.n_assets)]  # headroom for drops
    tickers = [ticker for ticker, _, _ in pool]
    scores = {ticker: score for ticker, score, _ in pool}  # noqa: C416 -- readability

    # Liquidity floor: median daily ADV in USD (currency-aware, §5.1.5).
    currencies = {  # noqa: C416 -- readability
        ticker: currency
        for ticker, currency in (
            await session.execute(
                select(Company.ticker, Company.currency).where(Company.ticker.in_(tickers))
            )
        ).all()
    }
    pairs = {
        f"{currency}USD"
        for currency in currencies.values()
        if currency != "USD" and currency is not None
    }
    fx_rates = await _fx_rates(session, pairs)

    returns_matrix, kept = await _price_matrix(session, tickers)
    if len(kept) < request.n_assets:
        raise CandidatePoolTooSmallError(
            f"only {len(kept)} of {len(tickers)} candidates have enough aligned "
            f"price history for the covariance — {request.n_assets} were requested"
        )

    # Liquidity filter on the kept set. Missing FX fails closed (§4.3):
    # a non-USD name without today's rate cannot be honestly compared to
    # a USD floor, so it is excluded rather than silently mis-converted.
    adv_by_ticker = await _median_adv(session, kept)
    liquid: list[str] = []
    missing_fx: set[str] = set()
    for ticker in kept:
        adv_usd = adv_by_ticker.get(ticker, 0.0)
        currency = currencies.get(ticker, "USD")
        if currency and currency != "USD":
            rate = fx_rates.get(f"{currency}USD")
            if rate is None:
                missing_fx.add(str(currency))
                continue
            adv_usd *= rate
        if adv_usd >= request.min_adv_usd:
            liquid.append(ticker)
    if len(liquid) < request.n_assets:
        fx_note = (
            f" (no {', '.join(sorted(missing_fx))}→USD rate for today — "
            "those names were excluded rather than mis-converted)"
            if missing_fx
            else ""
        )
        raise CandidatePoolTooSmallError(
            f"only {len(liquid)} candidates pass the ${request.min_adv_usd:,.0f} "
            f"liquidity floor — {request.n_assets} were requested{fx_note}"
        )

    # Restrict to the liquid, history-complete set (top-N by score).
    ordered = [ticker for ticker in tickers if ticker in set(liquid)]
    selected = ordered[: request.n_assets]
    if len(selected) < request.n_assets:
        raise CandidatePoolTooSmallError(
            f"candidate pool has {len(selected)} usable companies but "
            f"{request.n_assets} were requested"
        )

    index_of = {ticker: kept.index(ticker) for ticker in selected}
    sub_returns = returns_matrix[[index_of[t] for t in selected]]
    cov = ledoit_wolf_covariance(sub_returns.T) * 252.0

    # μ blend: shrunk historical mean + score-implied anchor (§4.4).
    hist_mean = shrink_historical_mean(sub_returns.mean(axis=1) * 252.0)
    score_implied = np.array([_score_implied_return(scores[ticker]) for ticker in selected])
    mu = 0.5 * hist_mean + 0.5 * score_implied

    sector_list = [next(s for t, _, s in pool if t == ticker) for ticker in selected]
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=selected,
        sectors=sector_list,
        params=OptimizerParams(
            n_assets=len(selected),
            gamma=request.gamma,
            max_weight=request.max_weight,
            sector_cap=request.sector_cap,
            min_weight=request.min_weight,
            include_frontier=request.include_frontier,
        ),
    )

    weights_array = np.array([result.weights[t] for t in selected])
    contributions = risk_contributions(weights_array, cov)
    contribution_total = float(contributions.sum())
    if contribution_total <= 0:
        # Degenerate (zero-variance) covariance: attribute risk equally.
        fractional = [1.0 / len(selected)] * len(selected)
    else:
        fractional = [float(c) / contribution_total for c in contributions]

    # Round to the persistence precision (Numeric(8,6)) so a saved
    # portfolio reloads identically (§4.4 round-trip contract).
    weights = {ticker: round(weight, 6) for ticker, weight in result.weights.items()}
    drift = 1.0 - sum(weights.values())
    if abs(drift) > 1e-9:
        # Absorb the rounding drift on a weight with headroom below the
        # cap — adding to a cap-touching weight would breach max_weight.
        cap = request.max_weight
        candidates = [t for t in weights if weights[t] + drift <= cap + 1e-9]
        target = max(candidates or weights, key=lambda t: weights[t])
        weights[target] = round(weights[target] + drift, 6)
    # Dropped names (0 weight) are not holdings; the saved portfolio reloads without them.
    weights = {ticker: weight for ticker, weight in weights.items() if weight > 0}

    # Correlation matrix of the selected names (heatmap input, §4.4).
    # A zero-variance asset (flat series) would give 0/0 = NaN, which is
    # not valid JSON — guard it to a neutral zero correlation.
    std = np.sqrt(np.diag(cov))
    safe_std = np.where(std > 0, std, 1.0)
    corr = cov / np.outer(safe_std, safe_std)
    zero_var = std <= 0
    if zero_var.any():
        corr[zero_var, :] = 0.0
        corr[:, zero_var] = 0.0
        np.fill_diagonal(corr, np.where(zero_var, 0.0, 1.0))
    np.clip(corr, -1.0, 1.0, out=corr)
    # The heatmap shows the holdings only (names dropped below the minimum weight excluded).
    held = [i for i, ticker in enumerate(selected) if ticker in weights]
    correlation = {
        "tickers": [selected[i] for i in held],
        "matrix": [[round(float(corr[i, j]), 6) for j in held] for i in held],
    }

    holdings = [
        {
            "ticker": ticker,
            "weight": weights[ticker],
            "sector": sector,
            "risk_contribution": round(frac, 6),
        }
        for ticker, sector, frac in zip(selected, sector_list, fractional, strict=True)
        if ticker in weights
    ]
    metrics = {
        "exp_return": round(result.exp_return, 4),
        "exp_vol": round(result.exp_vol, 4),
        "sharpe": round(result.sharpe, 4),
        "effective_n": round(result.effective_n, 4),
    }

    explanation = _explain(result, selected, contributions, request)

    return PortfolioResult(
        portfolio_id=f"pf-{uuid.uuid4().hex[:12]}",
        weights=weights,
        metrics=metrics,
        frontier=(
            [
                {
                    "kind": point.kind,
                    "exp_return": point.exp_return,
                    "exp_vol": point.exp_vol,
                    "sharpe": point.sharpe,
                    "weights": point.weights,
                }
                for point in result.frontier
            ]
            if result.frontier
            else None
        ),
        explanation=explanation,
        binding_constraints=result.binding_constraints,
        dropped=result.dropped,
        fx_rates_used=fx_rates,
        holdings=holdings,
        correlation=correlation,
        params={
            "n_assets": request.n_assets,
            "universe": request.universe,
            "max_weight": request.max_weight,
            "sector_cap": request.sector_cap,
            "min_weight": request.min_weight,
            "gamma": request.gamma,
            "min_adv_usd": request.min_adv_usd,
        },
    )


async def _median_adv(session: AsyncSession, tickers: list[str]) -> dict[str, float]:
    """Median daily ADV (shares × close) over the last 60 days per ticker."""
    cutoff = date.today() - timedelta(days=90)
    rows = (
        await session.execute(
            select(PriceDaily.ticker, PriceDaily.date, PriceDaily.volume, PriceDaily.close)
            .where(PriceDaily.ticker.in_(tickers), PriceDaily.date >= cutoff)
            .order_by(PriceDaily.date.asc())
        )
    ).all()
    per_ticker: dict[str, list[float]] = {}
    for ticker, _day, volume, close in rows:
        per_ticker.setdefault(ticker, []).append(float(volume) * float(close))
    return {ticker: float(np.median(values)) for ticker, values in per_ticker.items() if values}


def _explain(
    result: Any,
    selected: list[str],
    contributions: np.ndarray,
    request: PortfolioRequest,
) -> str:
    """The rule-based explanation of the optimization outcome (§4.4)."""
    top = sorted(result.weights.items(), key=lambda item: -item[1])[:3]
    top_text = ", ".join(f"{ticker} {weight:.1%}" for ticker, weight in top)
    parts = [
        f"The optimizer selected {len(selected)} names from the scored pool, "
        f"maximizing expected return minus {request.gamma:g}× half the variance.",
        f"Largest positions: {top_text}.",
        f"Effective number of positions: {result.effective_n:.1f} "
        "(1/HHI of the weights — concentration in plain terms).",
    ]
    if result.binding_constraints:
        parts.append(
            f"Binding constraints: {'; '.join(result.binding_constraints)} — "
            "the optimizer wanted to deviate but the design caps held."
        )
    if result.dropped:
        parts.append(
            f"Dropped below the {request.min_weight:.0%} minimum weight and "
            f"re-normalized: {', '.join(result.dropped)}."
        )
    parts.append(
        "Expected return blends the shrunk historical mean with the "
        "score-implied anchor; the covariance is Ledoit–Wolf shrunk. "
        "Model estimates, not advice."
    )
    return " ".join(parts)


async def persist_portfolio(session: AsyncSession, result: PortfolioResult) -> None:
    """Persist the optimization result to the ``portfolio*`` tables."""
    from app.db.models import Portfolio, PortfolioHolding, PortfolioMetrics

    now = datetime.now(tz=UTC)
    session.add(
        Portfolio(
            portfolio_id=result.portfolio_id,
            created_at=now,
            params_json=result.params,
            universe=str(result.params.get("universe", "all")),
            solver="scipy-slsqp",
            status="ok",
        )
    )
    scores = {  # noqa: C416 -- readability
        ticker: score
        for ticker, score in (
            await session.execute(
                select(CompositeScore.ticker, CompositeScore.score).where(
                    CompositeScore.ticker.in_(result.weights),
                    CompositeScore.run_id
                    == select(CompositeScore.run_id)
                    .order_by(CompositeScore.computed_at.desc())
                    .limit(1)
                    .scalar_subquery(),
                )
            )
        ).all()
    }
    holdings_by_ticker = {h["ticker"]: h for h in result.holdings}
    for ticker, weight in result.weights.items():
        if weight <= 0:
            continue  # dropped names are not holdings (no dust rows, §4.4)
        holding = holdings_by_ticker.get(ticker)
        session.add(
            PortfolioHolding(
                portfolio_id=result.portfolio_id,
                ticker=ticker,
                weight=Decimal(str(round(weight, 6))),
                sector=holding["sector"] if holding else None,
                composite_score=(Decimal(str(scores[ticker])) if ticker in scores else None),
                exp_return=None,
                risk_contribution=(
                    Decimal(str(round(holding["risk_contribution"], 6))) if holding else None
                ),
            )
        )
    session.add(
        PortfolioMetrics(
            portfolio_id=result.portfolio_id,
            exp_return=Decimal(str(round(result.metrics["exp_return"], 6))),
            exp_vol=Decimal(str(round(result.metrics["exp_vol"], 6))),
            sharpe=Decimal(str(round(result.metrics["sharpe"], 6))),
            effective_n=Decimal(str(round(result.metrics["effective_n"], 6))),
            binding_constraints_json={
                "binding": result.binding_constraints,
                "frontier": result.frontier,
                "explanation": result.explanation,
            },
            computed_at=now,
        )
    )
    await session.commit()
    logger.info("portfolio_persisted", portfolio_id=result.portfolio_id)
