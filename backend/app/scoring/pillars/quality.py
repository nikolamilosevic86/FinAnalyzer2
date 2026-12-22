"""Quality pillar (P2.3, design §6.3).

Piotroski F-Score (0–9) from statements with point-in-time discipline
(prior-year values come from statements filed before the current one —
``filed_at`` ordering is enforced upstream by the EDGAR sync), Altman
Z-Score with manufacturer/non-manufacturer variants, and a sector-relative
profitability score. Pillar = 0.4·F + 0.2·Z + 0.4·profitability,
percentile-normalized; a missing component re-normalizes the blend; EU
names with missing statement fields degrade to N/A-with-reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.scoring.normalize import percentile_normalize

# Blend weights (design §6.3): F-Score 40%, Z-Score 20%, profitability 40%.
_W_F = 0.4
_W_Z = 0.2
_W_PROFIT = 0.4

# Altman Z weights (1968 manufacturer variant).
_Z_MANUFACTURER = {"wc": 1.2, "re": 1.4, "ebit": 3.3, "mve": 0.6, "sales": 1.0}
# Z'-prime (non-manufacturer / private-firm adapted) variant.
_Z_NONMANUFACTURER = {"wc": 6.56, "re": 3.26, "ebit": 6.72, "mve": 1.05, "sales": 0.0}

# Safe zones (manufacturer variant): Z > 2.99 safe, < 1.81 distress.
_Z_SAFE = 2.99
_Z_DISTRESS = 1.81


@dataclass(frozen=True)
class PillarResult:
    """Outcome of one pillar computation."""

    score: float | None
    is_na: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


def _ratio(numerator: Any, denominator: Any) -> float | None:
    """Safe ratio; None when the denominator is missing/zero."""
    if numerator is None or denominator in (None, 0):
        return None
    return float(numerator) / float(denominator)


def compute_f_score(statements: dict[str, Any]) -> dict[str, Any]:
    """Compute the nine Piotroski criteria from statement rows.

    Args:
        statements: Concept → ``{"current": v, "prior": pv}`` payloads
            (shape produced by ``tests.fixtures.statements.make_statements``
            and the EDGAR statement sync).

    Returns:
        A dict with the nine criterion names (0/1 each), the ``total``,
        and a ``missing`` list of criteria that could not be evaluated
        (flagged, never silently scored 0 — design §4.3).
    """

    def get(concept: str, period: str) -> Any:
        return statements.get(concept, {}).get(period)

    ni = get("NetIncomeLoss", "current")
    assets = get("Assets", "current")
    ocf = get("NetCashProvidedByUsedInOperatingActivities", "current")
    ni_prior = get("NetIncomeLoss", "prior")
    assets_prior = get("Assets", "prior")
    debt = get("LongTermDebtNoncurrent", "current")
    debt_prior = get("LongTermDebtNoncurrent", "prior")
    ca = get("AssetsCurrent", "current")
    cl = get("LiabilitiesCurrent", "current")
    ca_prior = get("AssetsCurrent", "prior")
    cl_prior = get("LiabilitiesCurrent", "prior")
    shares = get("CommonStockSharesOutstanding", "current")
    shares_prior = get("CommonStockSharesOutstanding", "prior")
    revenue = get("Revenues", "current")
    revenue_prior = get("Revenues", "prior")
    gp = get("GrossProfit", "current")
    gp_prior = get("GrossProfit", "prior")

    roa = _ratio(ni, assets)
    roa_prior = _ratio(ni_prior, assets_prior)
    leverage = _ratio(debt, assets)
    leverage_prior = _ratio(debt_prior, assets_prior)
    current_ratio = _ratio(ca, cl)
    current_ratio_prior = _ratio(ca_prior, cl_prior)
    gross_margin = _ratio(gp, revenue)
    gross_margin_prior = _ratio(gp_prior, revenue_prior)
    asset_turnover = _ratio(revenue, assets)
    asset_turnover_prior = _ratio(revenue_prior, assets_prior)

    criteria: dict[str, int | None] = {
        "roa_positive": None if roa is None else int(roa > 0),
        "ocf_positive": None if ocf is None else int(float(ocf) > 0),
        "delta_roa": None if roa is None or roa_prior is None else int(roa > roa_prior),
        "accruals": None if ocf is None or ni is None else int(float(ocf) > float(ni)),
        "delta_leverage": (
            None if leverage is None or leverage_prior is None else int(leverage < leverage_prior)
        ),
        "delta_current_ratio": (
            None
            if current_ratio is None or current_ratio_prior is None
            else int(current_ratio > current_ratio_prior)
        ),
        "no_issuance": (
            None
            if shares is None or shares_prior is None
            else int(float(shares) <= float(shares_prior))
        ),
        "delta_gross_margin": (
            None
            if gross_margin is None or gross_margin_prior is None
            else int(gross_margin > gross_margin_prior)
        ),
        "delta_asset_turnover": (
            None
            if asset_turnover is None or asset_turnover_prior is None
            else int(asset_turnover > asset_turnover_prior)
        ),
    }

    missing = [name for name, value in criteria.items() if value is None]
    total = sum(value for value in criteria.values() if value is not None)
    return {**criteria, "total": total, "missing": missing}


def altman_z_score(
    *,
    working_capital: float,
    retained_earnings: float,
    ebit: float,
    market_cap: float,
    total_liabilities: float,
    total_assets: float,
    revenue: float,
    manufacturer: bool = True,
) -> float:
    """Altman Z-Score (bankruptcy risk; design §6.3).

    Args:
        working_capital: Current assets − current liabilities.
        retained_earnings: Cumulative retained earnings.
        ebit: Earnings before interest and taxes.
        market_cap: Market value of equity.
        total_liabilities: Total liabilities.
        total_assets: Total assets.
        revenue: Total revenue.
        manufacturer: Use the 1968 manufacturer weights (default) or the
            non-manufacturer variant (drops the sales term).

    Returns:
        The Z-Score (unitless). > 2.99 safe, < 1.81 distress (manufacturer).
    """
    weights = _Z_MANUFACTURER if manufacturer else _Z_NONMANUFACTURER
    if total_assets == 0 or total_liabilities == 0:
        message = "total_assets and total_liabilities must be non-zero"
        raise ValueError(message)
    x1 = working_capital / total_assets
    x2 = retained_earnings / total_assets
    x3 = ebit / total_assets
    x4 = market_cap / total_liabilities
    x5 = revenue / total_assets
    return (
        weights["wc"] * x1
        + weights["re"] * x2
        + weights["ebit"] * x3
        + weights["mve"] * x4
        + weights["sales"] * x5
    )


def compute_quality_pillar(
    *,
    f_score: float | None,
    z_score: float | None,
    profitability: float | None,
    f_cross_section: list[float],
    z_cross_section: list[float],
    profitability_cross_section: list[float],
) -> PillarResult:
    """Blend F-Score, Z-Score, and profitability (40/20/40, §6.3).

    Args:
        f_score: This name's F-Score (0–9).
        z_score: This name's Z-Score.
        profitability: This name's profitability metric (e.g. ROE).
        f_cross_section: Universe F-Scores to percentile against.
        z_cross_section: Universe Z-Scores.
        profitability_cross_section: Universe profitability values.

    Returns:
        A :class:`PillarResult`; a missing component re-normalizes the
        blend, and all-missing is N/A with reason.
    """
    components: list[tuple[float, float]] = []  # (weight, normalized score)
    used: list[str] = []

    if f_score is not None and len(f_cross_section) >= 2:
        components.append((_W_F, percentile_normalize(f_cross_section, float(f_score))))
        used.append("f_score")
    if z_score is not None and len(z_cross_section) >= 2:
        components.append((_W_Z, percentile_normalize(z_cross_section, float(z_score))))
        used.append("z_score")
    if profitability is not None and len(profitability_cross_section) >= 2:
        components.append(
            (_W_PROFIT, percentile_normalize(profitability_cross_section, float(profitability)))
        )
        used.append("profitability")

    if not components:
        return PillarResult(
            score=None,
            is_na=True,
            detail={"reason": "no quality components computable (missing statements)"},
        )

    total_weight = sum(weight for weight, _ in components)
    score = round(sum(value * weight / total_weight for weight, value in components), 2)
    return PillarResult(
        score=score,
        detail={
            "components": used,
            "renormalized": len(components) < 3,
            "z_safe_zone": z_score is not None and z_score > _Z_SAFE,
            "z_distress_zone": z_score is not None and z_score < _Z_DISTRESS,
        },
    )
