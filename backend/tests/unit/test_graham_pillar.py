"""Graham intrinsic-value pillar tests (P2.4, design §6.6).

V = [EPS × (8.5 + 2g) × 4.4] / Y — hand-computed reference values;
guardrails (growth cap, negative-EPS N/A, monotonic MoS mapping).
"""

from __future__ import annotations

import pytest
from app.scoring.pillars.graham import (
    GRAHAM_BASE_PE,
    YIELD_BASELINE,
    compute_graham_pillar,
    graham_intrinsic_value,
    margin_of_safety,
    mos_to_score,
)


def test_graham_formula_reference_values() -> None:
    """Hand-computed V for known EPS/g/Y.

    EPS=5, g=5 (%), Y=4.4: V = 5 × (8.5 + 10) × 4.4 / 4.4 = 5 × 18.5 = 92.5
    """
    v = graham_intrinsic_value(eps=5.0, growth_g=5.0, bond_yield_y=4.4)
    assert v == pytest.approx(92.5)


def test_graham_formula_yield_deflation() -> None:
    """Higher rates deflate V: Y=8.8 halves the valuation vs Y=4.4."""
    v_low = graham_intrinsic_value(eps=5.0, growth_g=5.0, bond_yield_y=4.4)
    v_high = graham_intrinsic_value(eps=5.0, growth_g=5.0, bond_yield_y=8.8)
    assert v_high == pytest.approx(v_low / 2)


def test_growth_capped_minus5_to_15() -> None:
    """g is clamped to [−5, +15] before entering the formula."""
    assert graham_intrinsic_value(eps=5.0, growth_g=30.0, bond_yield_y=4.4) == (
        graham_intrinsic_value(eps=5.0, growth_g=15.0, bond_yield_y=4.4)
    )
    assert graham_intrinsic_value(eps=5.0, growth_g=-50.0, bond_yield_y=4.4) == (
        graham_intrinsic_value(eps=5.0, growth_g=-5.0, bond_yield_y=4.4)
    )


def test_negative_eps_is_na_with_reason() -> None:
    """EPS ≤ 0 → N/A with reason (no fabricated value)."""
    result = compute_graham_pillar(eps=-1.0, growth_g=5.0, bond_yield_y=4.4, price=50.0)
    assert result.score is None
    assert result.is_na is True
    assert "negative or missing earnings" in result.detail["reason"].lower()


def test_mos_mapping_monotonic() -> None:
    """MoS +50% → 100, 0 → 50, −50% → 0; linear in between."""
    assert mos_to_score(0.5) == 100.0
    assert mos_to_score(0.0) == 50.0
    assert mos_to_score(-0.5) == 0.0
    assert mos_to_score(0.25) == 75.0
    # Monotonic non-decreasing
    scores = [mos_to_score(mos / 100.0) for mos in range(-60, 61, 10)]
    assert scores == sorted(scores)


def test_mos_mapping_clamped() -> None:
    """MoS beyond ±50% clamps to the 0/100 bounds."""
    assert mos_to_score(1.0) == 100.0
    assert mos_to_score(-1.0) == 0.0


def test_margin_of_safety_formula() -> None:
    """MoS = (V − price) / V."""
    assert margin_of_safety(intrinsic_v=100.0, price=50.0) == pytest.approx(0.5)
    assert margin_of_safety(intrinsic_v=100.0, price=150.0) == pytest.approx(-0.5)


def test_winsorized_extremes() -> None:
    """Extreme MoS values are winsorized before mapping (§6.6)."""
    # A +500% MoS clamps to the +50% bound → 100.
    result = compute_graham_pillar(eps=5.0, growth_g=5.0, bond_yield_y=4.4, price=10.0)
    assert result.score == 100.0


def test_eu_names_use_us_aaa_baseline() -> None:
    """European names use the same US AAA baseline (documented §6.6)."""
    eu = compute_graham_pillar(eps=5.0, growth_g=5.0, bond_yield_y=4.4, price=50.0, currency="EUR")
    us = compute_graham_pillar(eps=5.0, growth_g=5.0, bond_yield_y=4.4, price=50.0, currency="USD")
    assert eu.score == us.score
    assert eu.detail["baseline"] == "us_aaa"


def test_constants_match_design() -> None:
    """Graham constants: base P/E 8.5, baseline yield 4.4 (§6.6)."""
    assert GRAHAM_BASE_PE == 8.5
    assert YIELD_BASELINE == 4.4


def test_inputs_persisted_in_detail() -> None:
    """Raw V, price, MoS, and inputs are stored (never mapping-only)."""
    result = compute_graham_pillar(eps=5.0, growth_g=5.0, bond_yield_y=4.4, price=50.0)
    for key in ("intrinsic_v", "price", "mos", "eps", "growth_g", "bond_yield_y"):
        assert key in result.detail


def test_a_negative_intrinsic_value_is_na_not_a_perfect_score() -> None:
    """g < −4.25 makes 8.5 + 2g negative; MoS of a negative V is meaningless."""
    result = compute_graham_pillar(eps=5.0, growth_g=-5.0, bond_yield_y=5.0, price=100.0)

    assert result.is_na
    assert result.score is None
    assert "intrinsic value" in result.detail["reason"]


def test_yield_is_floored_at_the_graham_baseline() -> None:
    """In a low-rate regime V would explode; Y is floored at 4.4% (§6.6)."""
    low = compute_graham_pillar(eps=5.0, growth_g=0.0, bond_yield_y=1.0, price=50.0)

    assert low.detail["bond_yield_y"] == 4.4
    assert low.detail["intrinsic_v"] == pytest.approx(5.0 * 8.5)


def test_detail_stores_the_capped_growth_actually_used() -> None:
    result = compute_graham_pillar(eps=5.0, growth_g=40.0, bond_yield_y=4.4, price=50.0)

    assert result.detail["growth_g"] == 15.0
    assert result.detail["growth_capped"] is True
    assert result.detail["growth_input"] == 40.0
