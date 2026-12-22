"""Ledoit–Wolf covariance shrinkage (P6.3, design §4.4).

Sample covariances of financial returns are noisy — especially when the
asset count approaches the observation count. The Ledoit–Wolf estimator
shrinks the sample covariance toward a scaled identity target, which
stabilizes the optimizer's input (design §4.4: "Ledoit–Wolf covariance").
"""

from __future__ import annotations

import numpy as np
from sklearn.covariance import LedoitWolf


def ledoit_wolf_covariance(returns: np.ndarray) -> np.ndarray:
    """The Ledoit–Wolf shrunk covariance of the return columns.

    Args:
        returns: Observations × assets matrix of periodic returns.

    Returns:
        The shrunk covariance matrix (assets × assets), symmetric PSD.
    """
    if returns.ndim != 2 or returns.shape[0] < 2:
        message = "returns must be a (observations, assets) matrix with >= 2 rows"
        raise ValueError(message)
    shrunk: np.ndarray = LedoitWolf().fit(returns).covariance_
    return shrunk
