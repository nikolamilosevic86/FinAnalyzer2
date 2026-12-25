"""Graham intrinsic-value pillar (P2.4, design §6.6).

Benjamin Graham's *revised* formula:

    V = [EPS × (8.5 + 2g) × 4.4] / Y

- EPS: trailing twelve-month diluted EPS (reporting currency).
- g: expected 7–10y EPS growth (%), **capped to [−5, +15]** — the 2g term
  explodes for high-growth names and Graham warned against projecting fast
  growth far out.
- Y: current AAA corporate bond yield (FRED ``AAA``), **floored at 4.4%**
  (Graham's baseline — a low-rate regime would otherwise inflate V without
  bound); European names use the same US baseline (documented
  simplification, §6.6).
- EPS ≤ 0 → N/A with reason (no fabricated value); a non-positive V (only
  possible when g < −4.25) is also N/A — MoS of a negative V is meaningless.
- Without a growth estimate g = 0 (the zero-growth base). No free source
  supplies a 7–10y growth estimate in v1, so every name is currently valued
  as zero-growth (a conservative choice: growers look less undervalued).

Pillar score: MoS = (V − price)/V mapped monotonically to 0–100
(+50% → 100, 0 → 50, −50% → 0, linear between, clamped outside). Raw V,
price, MoS, and all inputs are stored — the mapping is never the only
thing visible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Graham constants (design §6.6).
GRAHAM_BASE_PE = 8.5
YIELD_BASELINE = 4.4

# Growth cap (design §6.6 guardrail).
_GROWTH_MIN = -5.0
_GROWTH_MAX = 15.0

# MoS → score mapping anchors (design §6.6).
_MOS_MAX = 0.5  # +50% → 100
_MOS_MIN = -0.5  # −50% → 0


@dataclass(frozen=True)
class PillarResult:
    """Outcome of one pillar computation."""

    score: float | None
    is_na: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


def graham_intrinsic_value(*, eps: float, growth_g: float, bond_yield_y: float) -> float:
    """Compute Graham's revised intrinsic value V.

    Args:
        eps: Trailing twelve-month diluted EPS (reporting currency).
        growth_g: Expected 7–10y EPS growth in percent (clamped to
            [−5, +15] per the design guardrail).
        bond_yield_y: Current AAA corporate bond yield in percent.

    Returns:
        The intrinsic value V in the EPS's currency.

    Raises:
        ValueError: If ``bond_yield_y`` is not positive (division guard).
    """
    if bond_yield_y <= 0:
        message = f"bond_yield_y must be positive, got {bond_yield_y}"
        raise ValueError(message)
    return eps * (GRAHAM_BASE_PE + 2 * cap_growth(growth_g)) * YIELD_BASELINE / bond_yield_y


def cap_growth(growth_g: float) -> float:
    """Clamp expected growth (%) to the design guardrail [−5, +15]."""
    return min(max(growth_g, _GROWTH_MIN), _GROWTH_MAX)


def margin_of_safety(*, intrinsic_v: float, price: float) -> float:
    """Margin of safety: (V − price) / V.

    Args:
        intrinsic_v: The intrinsic value V.
        price: The current market price.

    Returns:
        MoS as a decimal fraction (0.5 = price 50% below V).
    """
    if intrinsic_v == 0:
        message = "intrinsic_v must be non-zero"
        raise ValueError(message)
    return (intrinsic_v - price) / intrinsic_v


def mos_to_score(mos: float) -> float:
    """Map MoS to a 0–100 score, monotonic and clamped (design §6.6).

    Args:
        mos: Margin of safety as a decimal fraction.

    Returns:
        100 at MoS ≥ +0.5, 50 at 0, 0 at MoS ≤ −0.5, linear in between.
    """
    if mos >= _MOS_MAX:
        return 100.0
    if mos <= _MOS_MIN:
        return 0.0
    return (mos - _MOS_MIN) / (_MOS_MAX - _MOS_MIN) * 100.0


def compute_graham_pillar(
    *,
    eps: float | None,
    growth_g: float | None,
    bond_yield_y: float | None,
    price: float | None,
    currency: str = "USD",
) -> PillarResult:
    """Compute the Graham pillar score for one name.

    Args:
        eps: TTM diluted EPS (None/≤ 0 → N/A with reason).
        growth_g: Expected growth % (None → 0, the zero-growth base).
        bond_yield_y: AAA yield % (None or below 4.4 → the 4.4 baseline; EU
            names use the same US baseline per §6.6).
        price: Current price (None → N/A — no MoS without a price).
        currency: Reporting currency (informational; the baseline is US
            AAA for all names).

    Returns:
        A :class:`PillarResult` with the score and all raw inputs in
        ``detail`` (intrinsic_v, price, mos, eps, growth_g, bond_yield_y).
    """
    detail: dict[str, Any] = {"baseline": "us_aaa", "currency": currency}

    if eps is None or eps <= 0:
        return PillarResult(
            score=None,
            is_na=True,
            detail={
                **detail,
                "reason": "negative or missing earnings — graham formula undefined",
            },
        )
    if price is None or price <= 0:
        return PillarResult(
            score=None,
            is_na=True,
            detail={**detail, "reason": "no market price available"},
        )

    effective_yield = max(float(bond_yield_y), YIELD_BASELINE) if bond_yield_y else YIELD_BASELINE
    growth_input = float(growth_g) if growth_g is not None else 0.0
    effective_growth = cap_growth(growth_input)

    intrinsic_v = graham_intrinsic_value(
        eps=float(eps), growth_g=effective_growth, bond_yield_y=effective_yield
    )
    if intrinsic_v <= 0:
        return PillarResult(
            score=None,
            is_na=True,
            detail={
                **detail,
                "reason": "non-positive intrinsic value (growth too negative) — formula undefined",
            },
        )
    mos = margin_of_safety(intrinsic_v=intrinsic_v, price=float(price))
    score = round(mos_to_score(mos), 2)

    detail.update(
        {
            "intrinsic_v": round(intrinsic_v, 4),
            "price": float(price),
            "mos": round(mos, 4),
            "eps": float(eps),
            "growth_g": effective_growth,
            "growth_input": growth_input,
            "growth_capped": effective_growth != growth_input,
            "bond_yield_y": effective_yield,
            "yield_is_baseline": effective_yield == YIELD_BASELINE,
        }
    )
    return PillarResult(score=score, detail=detail)
