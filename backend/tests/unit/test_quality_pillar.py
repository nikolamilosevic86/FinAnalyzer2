"""Quality pillar tests (P2.3, design §6.3).

Each Piotroski criterion gets an isolated test with a crafted statement
fixture; Z-Score manufacturer vs non-manufacturer variants; the 40/20/40
blend.
"""

from __future__ import annotations

from app.scoring.pillars.quality import (
    altman_z_score,
    compute_f_score,
    compute_quality_pillar,
)

from fixtures.statements import make_statements

# --- Piotroski F-Score: one test per criterion (9 total) ----------------------


def test_fscore_roa_positive_scores_one() -> None:
    """Criterion 1: ROA > 0 → 1."""
    statements = make_statements(net_income=100, total_assets=1000)
    assert compute_f_score(statements)["roa_positive"] == 1


def test_fscore_roa_negative_scores_zero() -> None:
    """Criterion 1 (negative case): ROA ≤ 0 → 0."""
    statements = make_statements(net_income=-50, total_assets=1000)
    assert compute_f_score(statements)["roa_positive"] == 0


def test_fscore_ocf_positive_scores_one() -> None:
    """Criterion 2: operating cash flow > 0 → 1."""
    statements = make_statements(operating_cash_flow=200)
    assert compute_f_score(statements)["ocf_positive"] == 1


def test_fscore_ocf_negative_scores_zero() -> None:
    """Criterion 2 (negative case): OCF ≤ 0 → 0."""
    statements = make_statements(operating_cash_flow=-10)
    assert compute_f_score(statements)["ocf_positive"] == 0


def test_fscore_delta_roa_improving_scores_one() -> None:
    """Criterion 3: ROA up vs prior year → 1."""
    statements = make_statements(
        net_income=120, total_assets=1000, prior_net_income=100, prior_total_assets=1000
    )
    assert compute_f_score(statements)["delta_roa"] == 1


def test_fscore_delta_roa_declining_scores_zero() -> None:
    """Criterion 3 (negative case): ROA down → 0."""
    statements = make_statements(
        net_income=80, total_assets=1000, prior_net_income=100, prior_total_assets=1000
    )
    assert compute_f_score(statements)["delta_roa"] == 0


def test_fscore_accruals_ocf_above_ni_scores_one() -> None:
    """Criterion 4: OCF > net income (low accruals) → 1."""
    statements = make_statements(net_income=100, operating_cash_flow=150)
    assert compute_f_score(statements)["accruals"] == 1


def test_fscore_leverage_decreasing_scores_one() -> None:
    """Criterion 5: long-term debt ratio down → 1."""
    statements = make_statements(
        total_assets=1000,
        long_term_debt=300,
        prior_total_assets=1000,
        prior_long_term_debt=400,
    )
    assert compute_f_score(statements)["delta_leverage"] == 1


def test_fscore_current_ratio_up_scores_one() -> None:
    """Criterion 6: current ratio up → 1."""
    statements = make_statements(
        current_assets=500,
        current_liabilities=250,
        prior_current_assets=400,
        prior_current_liabilities=250,
    )
    assert compute_f_score(statements)["delta_current_ratio"] == 1


def test_fscore_no_share_issuance_scores_one() -> None:
    """Criterion 7: shares outstanding flat/down → 1."""
    statements = make_statements(shares_outstanding=1000, prior_shares_outstanding=1000)
    assert compute_f_score(statements)["no_issuance"] == 1


def test_fscore_share_issuance_scores_zero() -> None:
    """Criterion 7 (negative case): shares up (dilution) → 0."""
    statements = make_statements(shares_outstanding=1100, prior_shares_outstanding=1000)
    assert compute_f_score(statements)["no_issuance"] == 0


def test_fscore_gross_margin_up_scores_one() -> None:
    """Criterion 8: gross margin up → 1."""
    statements = make_statements(
        revenue=1000,
        gross_profit=400,
        prior_revenue=1000,
        prior_gross_profit=300,
    )
    assert compute_f_score(statements)["delta_gross_margin"] == 1


def test_fscore_asset_turnover_up_scores_one() -> None:
    """Criterion 9: asset turnover up → 1."""
    statements = make_statements(
        revenue=1200,
        total_assets=1000,
        prior_revenue=1000,
        prior_total_assets=1000,
    )
    assert compute_f_score(statements)["delta_asset_turnover"] == 1


def test_fscore_total_is_sum_of_criteria() -> None:
    """The F-Score total equals the sum of the nine criteria."""
    statements = make_statements(
        net_income=120,
        total_assets=1000,
        operating_cash_flow=150,
        prior_net_income=100,
        prior_total_assets=1000,
        long_term_debt=300,
        prior_long_term_debt=400,
        current_assets=500,
        current_liabilities=250,
        prior_current_assets=400,
        prior_current_liabilities=250,
        shares_outstanding=1000,
        prior_shares_outstanding=1000,
        revenue=1200,
        gross_profit=400,
        prior_revenue=1000,
        prior_gross_profit=300,
    )
    breakdown = compute_f_score(statements)
    criteria_sum = sum(v for k, v in breakdown.items() if k not in ("total", "missing"))
    assert breakdown["total"] == criteria_sum == 9


def test_fscore_missing_fields_flagged() -> None:
    """Missing statement fields are flagged, not silently scored 0."""
    statements = make_statements(net_income=100, total_assets=1000)
    breakdown = compute_f_score(statements)
    assert "missing" in breakdown
    assert len(breakdown["missing"]) > 0


# --- Altman Z-Score -----------------------------------------------------------


def test_altman_z_manufacturer_variant() -> None:
    """Manufacturer Z uses the 1.2/1.4/3.3/0.6/1.0 weights."""
    z = altman_z_score(
        working_capital=200,
        retained_earnings=300,
        ebit=150,
        market_cap=1000,
        total_liabilities=500,
        total_assets=1000,
        revenue=800,
        manufacturer=True,
    )
    # 1.2·0.2 + 1.4·0.3 + 3.3·0.15 + 0.6·2.0 + 1.0·0.8
    expected = 1.2 * 0.2 + 1.4 * 0.3 + 3.3 * 0.15 + 0.6 * 2.0 + 1.0 * 0.8
    assert z == expected


def test_altman_z_nonmanufacturer_variant() -> None:
    """Non-manufacturer Z drops the sales term (0.999/0.6/3.25/0.4 weights)."""
    z = altman_z_score(
        working_capital=200,
        retained_earnings=300,
        ebit=150,
        market_cap=1000,
        total_liabilities=500,
        total_assets=1000,
        revenue=800,
        manufacturer=False,
    )
    expected = 6.56 * 0.2 + 3.26 * 0.3 + 6.72 * 0.15 + 1.05 * 2.0
    assert z == expected


# --- pillar blend -------------------------------------------------------------


def test_quality_blend_weights_40_20_40() -> None:
    """Pillar = 0.4·F + 0.2·Z + 0.4·profitability (percentile-normalized)."""
    result = compute_quality_pillar(
        f_score=9.0,
        z_score=3.0,
        profitability=0.8,
        f_cross_section=[9.0, 5.0, 1.0],
        z_cross_section=[3.0, 2.0, 1.0],
        profitability_cross_section=[0.8, 0.4, 0.1],
    )
    # Percentiles (midpoint rule, n=3): best → (2+0.5)/3 = 83.33; median → 50.
    f_component = 83.33333333333333
    z_component = 83.33333333333333
    prof_component = 83.33333333333333
    expected = round(0.4 * f_component + 0.2 * z_component + 0.4 * prof_component, 2)
    assert result.score == expected
    assert result.detail["renormalized"] is False


def test_quality_missing_component_renormalizes() -> None:
    """A missing component re-normalizes the 40/20/40 blend."""
    result = compute_quality_pillar(
        f_score=9.0,
        z_score=None,
        profitability=0.8,
        f_cross_section=[9.0, 5.0, 1.0],
        z_cross_section=[3.0, 2.0, 1.0],
        profitability_cross_section=[0.8, 0.4, 0.1],
    )
    assert result.score is not None
    assert result.detail["renormalized"] is True


def test_quality_all_missing_is_na() -> None:
    """No components at all → N/A with reason."""
    result = compute_quality_pillar(
        f_score=None,
        z_score=None,
        profitability=None,
        f_cross_section=[],
        z_cross_section=[],
        profitability_cross_section=[],
    )
    assert result.score is None
    assert result.is_na is True
