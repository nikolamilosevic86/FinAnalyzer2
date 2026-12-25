"""Portfolio optimizer (P6.3, design §4.4).

Mean-variance optimization over the scored candidate pool with scipy
SLSQP (no new dependency; comfortably under the 5 s budget at N=50):

    maximize  μᵀw − (γ/2)·wᵀΣw
    s.t.      Σw = 1                (fully invested)
              0 ≤ w_i ≤ max_weight  (per-name cap, design default 25%)
              Σ_{i∈sector} w_i ≤ sector_cap  (design default 50%)
              w_i = 0 for excluded names

A name whose unconstrained optimum falls below ``min_weight`` is
**dropped** (weight exactly 0) and the rest re-normalize — the design
forbids dust positions. Infeasible constraint sets raise a typed error
naming the conflicting constraints.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.optimize import minimize

# Design §4.4 defaults.
DEFAULT_MAX_WEIGHT = 0.25
DEFAULT_SECTOR_CAP = 0.50
DEFAULT_MIN_WEIGHT = 0.02
DEFAULT_GAMMA = 2.5

# Annualized risk-free rate for Sharpe ratios (decimal fraction, §12.1).
RISK_FREE_RATE_ANNUAL = 0.04

# Numerical tolerance for constraint satisfaction checks.
_TOL = 1e-6


class InfeasibleConstraintsError(ValueError):
    """The constraint set admits no fully-invested portfolio."""


@dataclass(frozen=True)
class OptimizerParams:
    """Optimizer knobs (validated ranges land with the P6.4 API)."""

    n_assets: int
    gamma: float = DEFAULT_GAMMA
    max_weight: float = DEFAULT_MAX_WEIGHT
    sector_cap: float = DEFAULT_SECTOR_CAP
    min_weight: float = DEFAULT_MIN_WEIGHT
    exclude: list[str] = field(default_factory=list)
    include_frontier: bool = False


@dataclass(frozen=True)
class FrontierPoint:
    """One point on the efficient frontier."""

    kind: str  # "min_vol" | "max_sharpe" | "user"
    exp_return: float
    exp_vol: float
    sharpe: float
    weights: dict[str, float]


@dataclass(frozen=True)
class OptimizationResult:
    """The optimizer's output."""

    weights: dict[str, float]
    exp_return: float
    exp_vol: float
    sharpe: float
    effective_n: float
    binding_constraints: list[str] | None = None
    frontier: list[FrontierPoint] | None = None
    dropped: list[str] = field(default_factory=list)


def _validate(params: OptimizerParams, mu: np.ndarray, cov: np.ndarray) -> None:
    """Reject contradictory constraint sets with a typed, naming error."""
    if mu.shape[0] != params.n_assets or cov.shape != (params.n_assets, params.n_assets):
        raise InfeasibleConstraintsError(
            f"mu/cov dimensions {mu.shape}/{cov.shape} do not match n_assets={params.n_assets}"
        )
    if params.max_weight * params.n_assets < 1.0 - _TOL:
        raise InfeasibleConstraintsError(
            f"max_weight={params.max_weight} × {params.n_assets} names cannot "
            "reach a fully-invested portfolio (needs Σw = 1)"
        )
    if params.min_weight * params.n_assets > 1.0 + _TOL:
        raise InfeasibleConstraintsError(
            f"min_weight={params.min_weight} × {params.n_assets} names exceeds "
            "a fully-invested portfolio (needs Σw = 1)"
        )
    if params.min_weight > params.max_weight + _TOL:
        raise InfeasibleConstraintsError(
            f"min_weight={params.min_weight} exceeds max_weight={params.max_weight}"
        )


def _solve(
    mu: np.ndarray,
    cov: np.ndarray,
    params: OptimizerParams,
    allowed: np.ndarray,
    sector_masks: list[tuple[str, np.ndarray]],
    *,
    variance_only: bool = False,
) -> tuple[np.ndarray, list[str]]:
    """Maximize μᵀw − (γ/2)wᵀΣw (or minimize wᵀΣw) over the allowed names.

    Args:
        variance_only: Minimize portfolio variance alone (the frontier's
            minimum-volatility point); μ and γ are ignored.

    Returns:
        Weights and the names of binding constraints.
    """
    n = params.n_assets

    def objective(w: np.ndarray) -> float:
        if variance_only:
            return float(w @ cov @ w)
        return float(-(mu @ w) + 0.5 * params.gamma * (w @ cov @ w))

    def gradient(w: np.ndarray) -> np.ndarray:
        if variance_only:
            return np.asarray(2.0 * (cov @ w))
        grad: np.ndarray = -(mu - params.gamma * (cov @ w))
        return grad

    constraints: list[dict[str, Any]] = [
        {"type": "eq", "fun": lambda w: float(w.sum() - 1.0), "jac": lambda w: np.ones(n)}
    ]
    for sector_name, mask in sector_masks:
        constraints.append(
            {
                "type": "ineq",
                "fun": (
                    lambda w, m=mask, name=sector_name: float(params.sector_cap - (w * m).sum())
                ),
                "jac": (lambda w, m=mask: -m),
            }
        )

    bounds = [(0.0, params.max_weight if allowed[i] else 0.0) for i in range(n)]
    # Equal-weight start, tilted 1% toward the highest-μ name: an exactly
    # symmetric x0 can make SLSQP's first line-search step collapse on some
    # BLAS builds (observed on ubuntu x86_64), returning x0 unchanged.
    x0 = np.where(allowed, 1.0 / max(int(allowed.sum()), 1), 0.0)
    if n >= 2:
        top = max((i for i in range(n) if allowed[i]), key=lambda i: mu[i])
        bottom = min((i for i in range(n) if allowed[i]), key=lambda i: mu[i])
        if top != bottom:
            x0[top] += x0[top] * 0.01
            x0[bottom] -= x0[bottom] * 0.01

    outcome = minimize(
        objective,
        x0,
        jac=gradient,
        method="SLSQP",
        bounds=bounds,
        constraints=constraints,
        options={"maxiter": 500, "ftol": 1e-12},
    )
    if not outcome.success:
        # Retry once with a looser tolerance — SLSQP's linesearch can fail
        # on tiny problems with an over-tight ftol even at the optimum.
        outcome = minimize(
            objective,
            x0,
            jac=gradient,
            method="SLSQP",
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 1000, "ftol": 1e-9},
        )
    if not outcome.success:
        raise InfeasibleConstraintsError(f"optimizer did not converge: {outcome.message}")

    weights = np.clip(outcome.x, 0.0, None)
    weights = np.where(allowed, weights, 0.0)
    total = weights.sum()
    if total <= 0:
        raise InfeasibleConstraintsError("optimizer produced an all-zero portfolio")
    weights = weights / total

    binding: list[str] = []
    for i in range(n):
        if allowed[i] and weights[i] >= params.max_weight - _TOL:
            binding.append(f"max_weight binds for asset {i}")
    for sector_name, mask in sector_masks:
        if (weights * mask).sum() >= params.sector_cap - _TOL:
            binding.append(f"sector_cap binds for sector {sector_name}")
    return weights, binding


def optimize_portfolio(
    *,
    mu: np.ndarray,
    cov: np.ndarray,
    tickers: list[str],
    sectors: list[str | None],
    params: OptimizerParams,
) -> OptimizationResult:
    """Optimize the portfolio over the candidate pool (design §4.4).

    Args:
        mu: Expected returns (assets,) — the blend of shrunk historical
            and score-implied return.
        cov: The (shrunk) covariance matrix (assets × assets).
        tickers: Asset tickers in μ/cov order.
        sectors: Per-asset sector (None = no sector constraint).
        params: The optimizer knobs.

    Returns:
        An :class:`OptimizationResult` with weights, metrics, binding
        constraints, and (optionally) frontier points.

    Raises:
        InfeasibleConstraintsError: When the constraint set admits no
            solution (the error names the conflicting constraints).
    """
    _validate(params, mu, cov)
    excluded = set(params.exclude)
    allowed = np.array([ticker not in excluded for ticker in tickers])
    if int(allowed.sum()) == 0:
        raise InfeasibleConstraintsError("every name is excluded — nothing to optimize")

    sector_names = sorted({sector for sector in sectors if sector is not None})
    sector_masks = [
        (
            sector,
            np.array([1.0 if s == sector else 0.0 for s in sectors]),
        )
        for sector in sector_names
    ]

    weights, binding = _solve(mu, cov, params, allowed, sector_masks)

    # Min-weight drop: names below the floor are dropped and the rest
    # re-normalize (no dust positions, design §4.4).
    dropped: list[str] = []
    active = allowed.copy()
    for _ in range(params.n_assets):
        active_weights = weights * active
        total = active_weights.sum()
        below = [
            i
            for i in range(params.n_assets)
            if active[i] and 0.0 < active_weights[i] / total < params.min_weight
        ]
        if not below or int(active.sum()) <= 1:
            break
        # Never drop so many names that the weight cap can no longer reach Σw = 1;
        # the small positions are then kept (the caps take precedence over the floor).
        if (int(active.sum()) - len(below)) * params.max_weight < 1.0 - _TOL:
            break
        for i in below:
            active[i] = False
            dropped.append(tickers[i])
        weights, binding = _solve(mu, cov, params, active, sector_masks)

    final = weights * active
    final = final / final.sum()

    exp_return = float(mu @ final)
    exp_vol = float(np.sqrt(final @ cov @ final))
    sharpe = (exp_return - RISK_FREE_RATE_ANNUAL) / exp_vol if exp_vol > 0 else 0.0

    frontier: list[FrontierPoint] | None = None
    if params.include_frontier:
        frontier = _frontier(mu, cov, tickers, params, active, sector_masks, final)

    return OptimizationResult(
        weights={tickers[i]: float(final[i]) for i in range(params.n_assets)},
        exp_return=exp_return,
        exp_vol=exp_vol,
        sharpe=sharpe,
        effective_n=1.0 / float((final**2).sum()),
        binding_constraints=binding or None,
        frontier=frontier,
        dropped=dropped,
    )


def _frontier(
    mu: np.ndarray,
    cov: np.ndarray,
    tickers: list[str],
    params: OptimizerParams,
    active: np.ndarray,
    sector_masks: list[tuple[str, np.ndarray]],
    user_weights: np.ndarray,
) -> list[FrontierPoint]:
    """Min-vol, max-Sharpe, and the user's γ point on the frontier."""
    points: list[FrontierPoint] = []

    def metrics_for(w: np.ndarray, kind: str) -> FrontierPoint:
        exp_return = float(mu @ w)
        exp_vol = float(np.sqrt(w @ cov @ w))
        return FrontierPoint(
            kind=kind,
            exp_return=exp_return,
            exp_vol=exp_vol,
            sharpe=((exp_return - RISK_FREE_RATE_ANNUAL) / exp_vol if exp_vol > 0 else 0.0),
            weights={tickers[i]: float(w[i]) for i in range(params.n_assets)},
        )

    # Min-vol: pure variance minimization under the same constraints.
    try:
        w_min, _ = _solve(mu, cov, params, active, sector_masks, variance_only=True)
        w_min = w_min * active
        w_min = w_min / w_min.sum()
        points.append(metrics_for(w_min, "min_vol"))
    except InfeasibleConstraintsError:
        pass

    # Max-Sharpe: maximize μᵀw / σ(w) directly with SLSQP.
    def neg_sharpe(w: np.ndarray) -> float:
        vol = float(np.sqrt(w @ cov @ w))
        if vol <= 0:
            # Zero volatility is degenerate, not optimal: penalize it so the
            # solver never prefers the zero-vol corner when every Sharpe is
            # negative (all μ below the risk-free rate).
            return 1e9
        return -(float(mu @ w) - RISK_FREE_RATE_ANNUAL) / vol

    n = params.n_assets
    constraints: list[dict[str, Any]] = [{"type": "eq", "fun": lambda w: float(w.sum() - 1.0)}]
    for _sector_name, mask in sector_masks:
        constraints.append(
            {
                "type": "ineq",
                "fun": (lambda w, m=mask: float(params.sector_cap - (w * m).sum())),
            }
        )
    bounds = [(0.0, params.max_weight if active[i] else 0.0) for i in range(n)]
    # Symmetry-breaking tilt (same rationale as _solve).
    x0 = np.where(active, 1.0 / max(int(active.sum()), 1), 0.0)
    if n >= 2:
        top = max((i for i in range(n) if active[i]), key=lambda i: mu[i])
        bottom = min((i for i in range(n) if active[i]), key=lambda i: mu[i])
        if top != bottom:
            x0[top] += x0[top] * 0.01
            x0[bottom] -= x0[bottom] * 0.01
    outcome = minimize(
        neg_sharpe,
        x0,
        method="SLSQP",
        bounds=bounds,
        constraints=constraints,
        options={"maxiter": 500, "ftol": 1e-10},
    )
    if not outcome.success:
        # Retry once with a looser tolerance (same rationale as _solve).
        outcome = minimize(
            neg_sharpe,
            x0,
            method="SLSQP",
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 1000, "ftol": 1e-8},
        )
    if outcome.success:
        w_sharpe = np.clip(outcome.x, 0.0, None)
        w_sharpe = np.where(active, w_sharpe, 0.0)
        if w_sharpe.sum() > 0:
            w_sharpe = w_sharpe / w_sharpe.sum()
            points.append(metrics_for(w_sharpe, "max_sharpe"))

    points.append(metrics_for(user_weights, "user"))
    return points
