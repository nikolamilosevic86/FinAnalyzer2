"""Scoring pipeline: per-ticker inputs → six pillar scores (design §5.3 job 7, §6).

Pure functions — no I/O. The scoring job (:mod:`app.scoring.job`) loads
the latest stored inputs for every active ticker into
:class:`TickerInputs`, calls :func:`compute_pillar_scores`, and hands the
resulting ``pillar_scores`` to :func:`app.scoring.runner.run_scoring`.

Each pillar delegates to its tested module (``scoring/pillars/*``,
``nlp/aggregate``, ``ml/pillar``); this module only builds the
cross-sections and maps stored inputs onto the pillar signatures. A
pillar that cannot be computed is ``None`` (N/A with reason downstream),
never a fabricated value (design §4.3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.ml.pillar import compute_ml_pillar
from app.nlp.aggregate import aggregate_company_sentiment
from app.scoring.pillars.analysts import compute_analyst_pillar, revision_trend_from_history
from app.scoring.pillars.graham import compute_graham_pillar
from app.scoring.pillars.quality import altman_z_score, compute_f_score, compute_quality_pillar
from app.scoring.pillars.value import compute_value_pillar

# Risk bands on annualized 1y volatility (design §4.2): Low < 20% ≤
# Moderate ≤ 35% < High. Decimal fractions.
RISK_BAND_LOW_MAX_VOL = 0.20
RISK_BAND_MODERATE_MAX_VOL = 0.35

# Rating bucket → 1–5 consensus points (5 = strong buy, design §6.5).
_RATING_POINTS: dict[str, float] = {
    "strong_buy": 5.0,
    "buy": 4.0,
    "hold": 3.0,
    "sell": 2.0,
    "strong_sell": 1.0,
}

# Fundamentals snapshot keys consumed by the Value pillar (§6.2).
_VALUE_METRICS = ("pe_ratio", "forward_pe", "pb_ratio", "ps_ratio", "dividend_yield")

PILLARS = ("ml", "value", "quality", "graham", "sentiment", "analysts")


@dataclass
class AnalystInputs:
    """Stored analyst inputs for one ticker (design §6.5).

    Attributes:
        distribution_history: Newest-first rating-bucket snapshots.
        mean_target: Mean analyst price target (reporting currency).
        analyst_count: Number of covering analysts.
    """

    distribution_history: list[dict[str, int]] = field(default_factory=list)
    mean_target: float | None = None
    analyst_count: int | None = None


@dataclass
class TickerInputs:
    """Latest stored inputs for one ticker.

    Attributes:
        ticker: Ticker symbol.
        sector: Sector (drives the Value peer group; None = "Unclassified").
        currency: Reporting currency.
        fundamentals: Latest fundamentals snapshot payload.
        price: Latest close (reporting currency).
        statements: Concept → ``{"current", "prior"}`` from the two most
            recent annual statement periods.
        sentiment_items: Scored news (``published_at``, ``doc_score``,
            ``aspects``).
        analyst: Analyst inputs, or None without coverage.
        ml_probabilities: Model name → stored ``P(up ≥10% in 1y)``.
        volatility: Annualized 1y volatility (decimal fraction).
    """

    ticker: str
    sector: str | None
    currency: str
    fundamentals: dict[str, Any] = field(default_factory=dict)
    price: float | None = None
    statements: dict[str, dict[str, Any]] = field(default_factory=dict)
    sentiment_items: list[dict[str, Any]] = field(default_factory=list)
    analyst: AnalystInputs | None = None
    ml_probabilities: dict[str, float] = field(default_factory=dict)
    volatility: float | None = None


@dataclass
class PipelineResult:
    """Pillar scores plus the raw values persisted alongside the run.

    Attributes:
        pillar_scores: Ticker → pillar → 0–100 score (None = N/A).
        graham: Ticker → Graham raw inputs (for ``valuation_graham``).
        metrics: Ticker → display metrics (``risk_band``,
            ``annualized_vol``, ``dividend_yield``, derived multiples).
    """

    pillar_scores: dict[str, dict[str, float | None]] = field(default_factory=dict)
    graham: dict[str, dict[str, Any]] = field(default_factory=dict)
    metrics: dict[str, dict[str, Any]] = field(default_factory=dict)


def risk_band(annualized_vol: float | None) -> str | None:
    """Bucket annualized volatility into the design §4.2 risk band.

    Args:
        annualized_vol: Annualized 1y volatility, decimal fraction.

    Returns:
        ``Low`` / ``Moderate`` / ``High``, or None when unknown.
    """
    if annualized_vol is None:
        return None
    if annualized_vol < RISK_BAND_LOW_MAX_VOL:
        return "Low"
    if annualized_vol <= RISK_BAND_MODERATE_MAX_VOL:
        return "Moderate"
    return "High"


def consensus_from_distribution(distribution: dict[str, int]) -> float | None:
    """Mean rating on the 1–5 scale from a rating-bucket distribution.

    Args:
        distribution: Bucket → analyst count.

    Returns:
        The weighted mean rating (5 = strong buy), or None without ratings.
    """
    total = sum(float(distribution.get(bucket, 0)) for bucket in _RATING_POINTS)
    if total <= 0:
        return None
    points = sum(
        weight * float(distribution.get(bucket, 0)) for bucket, weight in _RATING_POINTS.items()
    )
    return points / total


def _number(value: Any) -> float | None:
    """A finite positive-or-negative float, or None for missing/non-numeric."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    return float(value)


def _stmt(inputs: TickerInputs, concept: str, period: str = "current") -> float | None:
    """One statement value (``current`` or ``prior``) for a concept."""
    return _number(inputs.statements.get(concept, {}).get(period))


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    """Safe ratio; None when either side is missing or the denominator ≤ 0."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def _value_metrics(inputs: TickerInputs) -> dict[str, float]:
    """Valuation multiples: snapshot first, statement-derived fallback.

    When the fundamentals snapshot is unavailable (Yahoo quote outage),
    P/E, P/S and P/B derive from EDGAR statements + the latest close so
    the Value pillar still scores US names.
    """
    metrics: dict[str, float] = {}
    for key in _VALUE_METRICS:
        value = _number(inputs.fundamentals.get(key))
        if value is not None:
            metrics[key] = value
    price = inputs.price
    eps = _number(inputs.fundamentals.get("eps_ttm")) or _stmt(inputs, "EarningsPerShareDiluted")
    shares = _stmt(inputs, "CommonStockSharesOutstanding")
    if "pe_ratio" not in metrics and price is not None:
        derived = _ratio(price, eps)
        if derived is not None:
            metrics["pe_ratio"] = round(derived, 4)
    if shares is not None and price is not None:
        market_cap = price * shares
        if "ps_ratio" not in metrics:
            derived = _ratio(market_cap, _stmt(inputs, "Revenues"))
            if derived is not None:
                metrics["ps_ratio"] = round(derived, 4)
        if "pb_ratio" not in metrics:
            derived = _ratio(market_cap, _stmt(inputs, "StockholdersEquity"))
            if derived is not None:
                metrics["pb_ratio"] = round(derived, 4)
    return metrics


def _quality_components(inputs: TickerInputs) -> tuple[float | None, float | None, float | None]:
    """(F-Score, Altman Z, ROE) for one ticker; None where not computable."""
    f_score: float | None = None
    if inputs.statements:
        f = compute_f_score(inputs.statements)
        # An F-Score with most criteria missing is not a signal (§4.3).
        evaluated = 9 - len(f["missing"])
        if evaluated >= _MIN_F_CRITERIA:
            f_score = float(f["total"]) * 9 / evaluated

    roe = _ratio(_stmt(inputs, "NetIncomeLoss"), _stmt(inputs, "StockholdersEquity"))

    z_score: float | None = None
    assets = _stmt(inputs, "Assets")
    liabilities = _stmt(inputs, "Liabilities")
    market_cap = _number(inputs.fundamentals.get("market_cap"))
    shares = _stmt(inputs, "CommonStockSharesOutstanding")
    if market_cap is None and shares is not None and inputs.price is not None:
        market_cap = shares * inputs.price
    parts = (
        _stmt(inputs, "AssetsCurrent"),
        _stmt(inputs, "LiabilitiesCurrent"),
        _stmt(inputs, "RetainedEarningsAccumulatedDeficit"),
        _stmt(inputs, "OperatingIncomeLoss"),
        _stmt(inputs, "Revenues"),
    )
    if (
        assets
        and liabilities
        and market_cap is not None
        and all(part is not None for part in parts)
    ):
        current_assets, current_liabilities, retained, ebit, revenue = (
            float(part) for part in parts if part is not None
        )
        z_score = altman_z_score(
            working_capital=current_assets - current_liabilities,
            retained_earnings=retained,
            ebit=ebit,
            market_cap=market_cap,
            total_liabilities=liabilities,
            total_assets=assets,
            revenue=revenue,
        )
    return f_score, z_score, roe


# Minimum evaluable Piotroski criteria for a usable F-Score (out of 9).
_MIN_F_CRITERIA = 5


def compute_pillar_scores(
    universe: list[TickerInputs],
    *,
    bond_yield_y: float | None,
    as_of: datetime,
) -> PipelineResult:
    """Compute all six pillar scores for the universe (design §6).

    Args:
        universe: Latest stored inputs, one per active ticker.
        bond_yield_y: Latest AAA yield in percent (None → 4.4 baseline).
        as_of: The scoring run's clock (sentiment recency weighting).

    Returns:
        A :class:`PipelineResult`; missing pillars are None, never zero.
    """
    result = PipelineResult()

    # --- Value (sector-relative, §6.2) ---
    value_rows: dict[str, dict[str, Any]] = {}
    for inputs in universe:
        row: dict[str, Any] = dict(_value_metrics(inputs))
        row["sector"] = inputs.sector
        value_rows[inputs.ticker] = row
    by_sector: dict[str | None, list[dict[str, Any]]] = {}
    for inputs in universe:
        by_sector.setdefault(inputs.sector, []).append(value_rows[inputs.ticker])
    all_rows = list(value_rows.values())

    # --- Quality cross-sections (§6.3) ---
    quality = {inputs.ticker: _quality_components(inputs) for inputs in universe}
    f_cross = [f for f, _, _ in quality.values() if f is not None]
    z_cross = [z for _, z, _ in quality.values() if z is not None]
    roe_cross = [r for _, _, r in quality.values() if r is not None]

    # --- Analysts cross-sections (§6.5) ---
    analyst_parts: dict[str, tuple[float | None, float | None, float | None, int | None]] = {}
    for inputs in universe:
        coverage = inputs.analyst
        if coverage is None:
            continue
        latest = coverage.distribution_history[0] if coverage.distribution_history else {}
        upside = (
            None
            if coverage.mean_target is None or not inputs.price
            else (coverage.mean_target - inputs.price) / inputs.price
        )
        count = coverage.analyst_count
        if count is None and latest:
            count = int(sum(latest.get(bucket, 0) for bucket in _RATING_POINTS))
        analyst_parts[inputs.ticker] = (
            upside,
            consensus_from_distribution(latest) if latest else None,
            revision_trend_from_history(coverage.distribution_history),
            count,
        )
    upside_cross = [p[0] for p in analyst_parts.values() if p[0] is not None]
    consensus_cross = [p[1] for p in analyst_parts.values() if p[1] is not None]
    revision_cross = [p[2] for p in analyst_parts.values() if p[2] is not None]
    breadth_cross = [p[3] for p in analyst_parts.values() if p[3] is not None]

    # --- ML (§6.1): stored probabilities, percentile across the universe ---
    predictions: dict[str, dict[str, Decimal]] = {}
    for inputs in universe:
        for model, probability in inputs.ml_probabilities.items():
            predictions.setdefault(model, {})[inputs.ticker] = Decimal(str(probability))

    for inputs in universe:
        ticker = inputs.ticker
        scores: dict[str, float | None] = dict.fromkeys(PILLARS)

        peers = by_sector.get(inputs.sector, all_rows)
        if len(peers) < _MIN_SECTOR_PEERS:
            peers = all_rows
        value = compute_value_pillar(value_rows[ticker], peers)
        scores["value"] = value.score

        eps = _number(inputs.fundamentals.get("eps_ttm")) or _stmt(
            inputs, "EarningsPerShareDiluted"
        )
        if eps is not None or inputs.price is not None:
            graham = compute_graham_pillar(
                eps=eps,
                growth_g=_number(inputs.fundamentals.get("growth_g")),
                bond_yield_y=bond_yield_y,
                price=inputs.price,
                currency=inputs.currency,
            )
            scores["graham"] = graham.score
            if not graham.is_na:
                result.graham[ticker] = graham.detail

        f_score, z_score, roe = quality[ticker]
        scores["quality"] = compute_quality_pillar(
            f_score=f_score,
            z_score=z_score,
            profitability=roe,
            f_cross_section=f_cross,
            z_cross_section=z_cross,
            profitability_cross_section=roe_cross,
        ).score

        # No news → no sentiment pillar: the neutral-50 low-coverage value
        # is a display convention, not a ranking signal (§6.4).
        if inputs.sentiment_items:
            scores["sentiment"] = aggregate_company_sentiment(
                inputs.sentiment_items, as_of=as_of
            ).pillar_score

        if ticker in analyst_parts:
            upside, consensus, revision, count = analyst_parts[ticker]
            scores["analysts"] = compute_analyst_pillar(
                implied_upside=upside,
                consensus=consensus,
                revision_trend=revision,
                analyst_count=count,
                upside_cross_section=upside_cross,
                consensus_cross_section=consensus_cross,
                revision_cross_section=revision_cross,
                breadth_cross_section=breadth_cross,
            ).score

        if inputs.ml_probabilities:
            scores["ml"] = compute_ml_pillar(
                ticker=ticker, model_predictions=predictions, artifacts={}
            ).score

        result.pillar_scores[ticker] = scores
        derived = _value_metrics(inputs)
        result.metrics[ticker] = {
            "annualized_vol": inputs.volatility,
            "risk_band": risk_band(inputs.volatility),
            "dividend_yield": derived.get("dividend_yield"),
            "pe_ratio": derived.get("pe_ratio"),
        }
    return result


# Below this many sector peers the Value pillar ranks against the whole
# universe instead (a 1–2 name sector has no meaningful cross-section).
_MIN_SECTOR_PEERS = 5
