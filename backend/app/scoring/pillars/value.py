"""Value pillar (P2.2, design §6.2).

Cross-sectional value score from sector-relative ranks of valuation
multiples. Lower-is-better metrics are inverted; the blended z-score is
mapped to a 0–100 percentile. Financials/REITs use sector-appropriate
metric subsets (earnings-based multiples are structurally misleading for
banks). Negative-earnings names are excluded from the cross-section, and
a name with no usable metrics is N/A with reason — never a fake score.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.scoring.normalize import percentile_normalize

# Metric → lower-is-better? (design §6.2). Yields are higher-is-better.
LOWER_IS_BETTER: dict[str, bool] = {
    "pe_ratio": True,
    "forward_pe": True,
    "pb_ratio": True,
    "ps_ratio": True,
    "ev_ebitda": True,
    "ev_fcf": True,
    "peg": True,
    "dividend_yield": False,
    "shareholder_yield": False,
}

# Sector-appropriate metric subsets (design §6.2): banks/REITs get
# earnings- or sales-based multiples excluded.
_DEFAULT_SUBSET = tuple(LOWER_IS_BETTER)
METRIC_SUBSETS: dict[str, tuple[str, ...]] = {
    "Financials": (
        "pb_ratio",
        "ev_ebitda",
        "dividend_yield",
        "shareholder_yield",
        "peg",
    ),
    "Real Estate": (
        "pb_ratio",
        "ev_ebitda",
        "dividend_yield",
        "shareholder_yield",
    ),
    "Utilities": _DEFAULT_SUBSET,
}


@dataclass(frozen=True)
class PillarResult:
    """Outcome of one pillar computation."""

    score: float | None
    is_na: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


def _subset_for(sector: str | None) -> tuple[str, ...]:
    """The metric subset for a sector (default: all metrics)."""
    if sector is None:
        return _DEFAULT_SUBSET
    return METRIC_SUBSETS.get(sector, _DEFAULT_SUBSET)


def compute_value_pillar(
    target: dict[str, Any],
    sector_peers: list[dict[str, Any]],
) -> PillarResult:
    """Compute the sector-relative value score for one name.

    Args:
        target: The name's valuation metrics (same keys as peers).
        sector_peers: The sector cross-section to rank against.

    Returns:
        A :class:`PillarResult` with a 0–100 score, or N/A with reason
        when no metric is usable.
    """
    sector = target.get("sector")
    metrics = _subset_for(sector if isinstance(sector, str) else None)

    per_metric_scores: list[float] = []
    used: list[str] = []
    for metric in metrics:
        target_value = target.get(metric)
        if not isinstance(target_value, int | float) or target_value <= 0:
            continue  # missing or non-positive (e.g. negative earnings)
        cross_section = [
            peer[metric]
            for peer in sector_peers
            if isinstance(peer.get(metric), int | float) and peer[metric] > 0
        ]
        if len(cross_section) < 2:
            continue  # no meaningful cross-section for this metric
        raw = percentile_normalize(cross_section, float(target_value))
        if LOWER_IS_BETTER[metric]:
            raw = 100.0 - raw  # invert: cheaper is better
        per_metric_scores.append(raw)
        used.append(metric)

    if not per_metric_scores:
        return PillarResult(
            score=None,
            is_na=True,
            detail={"reason": "no usable valuation metrics in sector cross-section"},
        )

    score = round(sum(per_metric_scores) / len(per_metric_scores), 2)
    return PillarResult(
        score=score,
        detail={"metrics_used": used, "sector": sector},
    )
