"""Portfolio optimizer tests (P6.3, design §4.4).

Mean-variance optimization over the scored candidate pool:

- maximize ``μᵀw − (γ/2)·wᵀΣw`` subject to the design constraints
  (fully-invested, weight caps, sector cap, min-weight drop);
- Σ from the **Ledoit–Wolf shrunk** covariance of historical returns;
- μ = blend of shrunk historical mean and score-implied return (§4.4);
- infeasible constraint sets raise a typed error naming the conflict;
- risk contributions sum to the total variance; effective N = 1/HHI.

The solver is scipy SLSQP (no new dependency; fast enough that N=50
optimizes in well under 5 s).
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from app.portfolio.covariance import ledoit_wolf_covariance
from app.portfolio.optimizer import (
    InfeasibleConstraintsError,
    OptimizerParams,
    optimize_portfolio,
)
from app.portfolio.risk import effective_n, risk_contributions

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _two_asset_inputs() -> tuple[np.ndarray, np.ndarray, list[str], list[str | None]]:
    """A hand-solvable 2-asset case: same vol, μ1 > μ2, zero correlation."""
    mu = np.array([0.10, 0.05])
    cov = np.array([[0.04, 0.0], [0.0, 0.04]])  # both 20% vol, uncorrelated
    tickers = ["AAA", "BBB"]
    sectors = ["Tech", "Tech"]
    return mu, cov, tickers, sectors


def _returns_matrix(n_assets: int = 5, n_days: int = 250, seed: int = 7) -> np.ndarray:
    """A deterministic synthetic returns matrix."""
    rng = np.random.default_rng(seed)
    return rng.normal(0.0004, 0.015, size=(n_days, n_assets))


# ---------------------------------------------------------------------------
# Objective + basic constraints
# ---------------------------------------------------------------------------


def test_qp_maximizes_mu_minus_gamma_half_variance() -> None:
    """Hand-solved 2-asset case: the weight tilts toward the higher-μ asset.

    With equal vols, zero correlation, γ=2: the unconstrained interior
    optimum puts more weight on the 10%-μ asset than the 5%-μ asset.
    """
    mu, cov, tickers, sectors = _two_asset_inputs()
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=tickers,
        sectors=sectors,
        params=OptimizerParams(n_assets=2, gamma=2.0, max_weight=0.75, sector_cap=1.0),
    )
    assert result.weights["AAA"] > result.weights["BBB"]
    assert result.weights["AAA"] + result.weights["BBB"] == pytest.approx(1.0)


def test_weights_sum_to_one() -> None:
    """Weights are fully invested (sum to 1 within tolerance)."""
    returns = _returns_matrix()
    result = optimize_portfolio(
        mu=returns.mean(axis=0) * 252,
        cov=returns.cov() * 252 if hasattr(returns, "cov") else np.cov(returns, rowvar=False) * 252,
        tickers=[f"T{i}" for i in range(returns.shape[1])],
        sectors=[None] * returns.shape[1],
        params=OptimizerParams(n_assets=returns.shape[1]),
    )
    assert sum(result.weights.values()) == pytest.approx(1.0, abs=1e-6)


def test_weight_caps_respected() -> None:
    """No weight exceeds the per-name cap; the cap binds when μ is extreme."""
    mu = np.array([0.50, 0.02, 0.01, 0.01])
    cov = np.eye(4) * 0.04
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=["A", "B", "C", "D"],
        sectors=["Tech", "Health", "Health", "Energy"],
        params=OptimizerParams(n_assets=4, max_weight=0.25, sector_cap=0.6),
    )
    assert all(weight <= 0.25 + 1e-6 for weight in result.weights.values())
    assert result.weights["A"] == pytest.approx(0.25, abs=1e-4)  # cap binds
    assert result.binding_constraints is not None
    assert any("max_weight" in binding for binding in result.binding_constraints)


def test_sector_cap_respected() -> None:
    """The per-sector cap bounds the summed weight of a sector's names."""
    mu = np.array([0.30, 0.28, 0.02])
    cov = np.eye(3) * 0.04
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=["A", "B", "C"],
        sectors=["Tech", "Tech", "Health"],
        params=OptimizerParams(n_assets=3, max_weight=0.5, sector_cap=0.6),
    )
    tech_total = result.weights["A"] + result.weights["B"]
    assert tech_total <= 0.6 + 1e-6


def test_excluded_tickers_zero_weight() -> None:
    """Excluded tickers get exactly zero weight."""
    mu = np.array([0.30, 0.10, 0.05])
    cov = np.eye(3) * 0.04
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=["A", "B", "C"],
        sectors=[None, None, None],
        params=OptimizerParams(n_assets=3, max_weight=0.6, exclude=["C"]),
    )
    assert result.weights["C"] == 0.0
    assert result.weights["A"] + result.weights["B"] == pytest.approx(1.0)


def test_min_weight_drops_and_renormalizes() -> None:
    """A name whose optimum falls below the min-weight floor is dropped.

    The remaining weights re-normalize to 1.
    """
    mu = np.array([0.30, 0.28, 0.001])
    cov = np.eye(3) * 0.04
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=["A", "B", "C"],
        sectors=[None, None, None],
        params=OptimizerParams(n_assets=3, max_weight=0.6, min_weight=0.05),
    )
    assert result.weights["C"] == 0.0  # dropped, not held at a dust weight
    assert sum(result.weights.values()) == pytest.approx(1.0, abs=1e-6)


def test_infeasible_constraints_typed_error() -> None:
    """A contradictory constraint set raises a typed error naming it."""
    mu = np.array([0.10, 0.10])
    cov = np.eye(2) * 0.04
    with pytest.raises(InfeasibleConstraintsError) as excinfo:
        optimize_portfolio(
            mu=mu,
            cov=cov,
            tickers=["A", "B"],
            sectors=["Tech", "Tech"],
            params=OptimizerParams(n_assets=2, max_weight=0.25, sector_cap=0.2),
        )
    # Two Tech names capped at 25% each can never reach the 100% floor
    # while the sector cap allows only 20%.
    message = str(excinfo.value)
    assert "sector_cap" in message or "max_weight" in message


# ---------------------------------------------------------------------------
# Covariance + risk metrics
# ---------------------------------------------------------------------------


def test_ledoit_wolf_covariance_used() -> None:
    """The shrunk covariance is PSD, square, and differs from the sample cov."""
    returns = _returns_matrix(n_assets=10, n_days=60)
    shrunk = ledoit_wolf_covariance(returns)
    sample = np.cov(returns, rowvar=False)
    assert shrunk.shape == (10, 10)
    assert np.allclose(shrunk, shrunk.T)
    assert np.linalg.eigvalsh(shrunk).min() > -1e-12  # PSD
    assert not np.allclose(shrunk, sample)  # shrinkage actually happened


def test_frontier_points_minvol_maxsharpe_user() -> None:
    """The frontier carries min-vol, max-Sharpe, and the user's γ point."""
    returns = _returns_matrix()
    mu = returns.mean(axis=0) * 252
    cov = np.cov(returns, rowvar=False) * 252
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=[f"T{i}" for i in range(len(mu))],
        sectors=[None] * len(mu),
        params=OptimizerParams(n_assets=len(mu), max_weight=0.4, include_frontier=True),
    )
    assert result.frontier is not None
    kinds = {point.kind for point in result.frontier}
    assert {"min_vol", "max_sharpe", "user"} <= kinds


def test_risk_contributions_sum_to_total() -> None:
    """Risk contributions sum to the portfolio variance."""
    returns = _returns_matrix()
    cov = np.cov(returns, rowvar=False) * 252
    mu = returns.mean(axis=0) * 252
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=[f"T{i}" for i in range(len(mu))],
        sectors=[None] * len(mu),
        params=OptimizerParams(n_assets=len(mu)),
    )
    weights = np.array([result.weights[f"T{i}"] for i in range(len(mu))])
    contributions = risk_contributions(weights, cov)
    assert contributions.sum() == pytest.approx(float(weights @ cov @ weights), rel=1e-6)


def test_effective_n_one_over_hhi() -> None:
    """Effective N = 1/HHI of the weights; equal weights → N."""
    assert effective_n(np.array([0.5, 0.5])) == pytest.approx(2.0)
    assert effective_n(np.array([1.0])) == pytest.approx(1.0)
    weights = np.array([0.7, 0.2, 0.1])
    hhi = float((weights**2).sum())
    assert effective_n(weights) == pytest.approx(1.0 / hhi)


# ---------------------------------------------------------------------------
# Performance
# ---------------------------------------------------------------------------


def test_optimization_under_5s_for_n50() -> None:
    """N=50 optimizes in well under 5 seconds (design §4.4)."""
    returns = _returns_matrix(n_assets=50, n_days=250, seed=11)
    mu = returns.mean(axis=0) * 252
    cov = np.cov(returns, rowvar=False) * 252
    start = time.perf_counter()
    optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=[f"T{i:02d}" for i in range(50)],
        sectors=[f"S{i % 5}" for i in range(50)],
        params=OptimizerParams(n_assets=50, include_frontier=True),
    )
    elapsed = time.perf_counter() - start
    assert elapsed < 5.0, f"optimization took {elapsed:.2f}s at N=50"


def test_min_vol_point_is_the_lowest_volatility_point_on_the_frontier() -> None:
    """High-return names are the volatile ones: the min-vol point must not chase return."""
    mu = np.linspace(0.15, 0.03, 10)
    vols = np.linspace(0.45, 0.10, 10)
    cov = np.diag(vols**2)
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=[f"T{i}" for i in range(10)],
        sectors=[None] * 10,
        params=OptimizerParams(n_assets=10, max_weight=0.25, include_frontier=True),
    )
    assert result.frontier is not None
    points = {point.kind: point for point in result.frontier}

    # Over the same selected names, nothing on the frontier may be less volatile.
    assert points["min_vol"].exp_vol <= min(p.exp_vol for p in result.frontier) + 1e-9
    assert points["min_vol"].exp_vol < points["user"].exp_vol


def test_dropping_small_names_stops_before_the_weight_cap_becomes_infeasible() -> None:
    """10 names × 11% cap: dropping one leaves 9 × 11% < 100%, so keep the small name."""
    mu = np.array([0.10] * 9 + [-0.30])
    cov = np.eye(10) * 0.04
    result = optimize_portfolio(
        mu=mu,
        cov=cov,
        tickers=[f"T{i}" for i in range(10)],
        sectors=[None] * 10,
        params=OptimizerParams(n_assets=10, max_weight=0.11, min_weight=0.02),
    )

    assert sum(result.weights.values()) == pytest.approx(1.0)
    assert max(result.weights.values()) <= 0.11 + 1e-6
    assert result.dropped == []
