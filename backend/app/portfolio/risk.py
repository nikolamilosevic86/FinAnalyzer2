"""Portfolio risk metrics (P6.3, design §4.4).

Pure functions over weights + covariance:

- **Risk contributions**: each name's contribution to total variance
  (``w_i · (Σw)_i``) — they sum exactly to the portfolio variance.
- **Effective N**: ``1 / HHI`` of the weights — the number of
  equal-weight positions carrying the same concentration.
"""

from __future__ import annotations

import numpy as np


def risk_contributions(weights: np.ndarray, cov: np.ndarray) -> np.ndarray:
    """Each asset's contribution to the portfolio variance.

    Args:
        weights: The weight vector (assets,).
        cov: The covariance matrix (assets × assets).

    Returns:
        The per-asset risk contributions; they sum to ``wᵀΣw``.
    """
    if weights.shape[0] != cov.shape[0]:
        message = "weights and covariance dimensions must match"
        raise ValueError(message)
    contributions: np.ndarray = weights * (cov @ weights)
    return contributions


def effective_n(weights: np.ndarray) -> float:
    """Effective number of positions: ``1 / HHI`` of the weights.

    Args:
        weights: The weight vector (assets,).

    Returns:
        Effective N — equal weights over N names give exactly N; a
        single 100% position gives 1.
    """
    total = float(weights.sum())
    if total <= 0:
        return 0.0
    normalized = weights / total
    hhi = float((normalized**2).sum())
    if hhi <= 0:
        return 0.0
    return 1.0 / hhi
