"""Analyst consensus pillar (P2.5, design §6.5).

Score = weighted blend (implied upside 40%, consensus 30%, revision trend
20%, breadth 10%), percentile-normalized. If price targets are missing
(yfinance target outage — §5.1.3), the implied-upside component is dropped
and the remaining weights re-normalize. Low breadth (< 5 analysts) is
flagged, not penalized silently.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.scoring.normalize import percentile_normalize

# Blend weights (design §6.5).
_W_UPSIDE = 0.4
_W_CONSENSUS = 0.3
_W_REVISION = 0.2
_W_BREADTH = 0.1

# Low-breadth threshold (design §6.5): < 5 analysts flagged.
_LOW_BREADTH = 5

# Consensus rating scale: Finnhub/yfinance use 1–5 (5 = strong buy).
_CONSENSUS_MIN = 1.0
_CONSENSUS_MAX = 5.0


@dataclass(frozen=True)
class PillarResult:
    """Outcome of one pillar computation."""

    score: float | None
    is_na: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


def revision_trend_from_history(
    history: list[dict[str, int]],
) -> float | None:
    """3-month rating-revision trend from Finnhub recommendation history.

    Args:
        history: Newest-first monthly snapshots with the five rating
            buckets (``strong_buy``, ``buy``, ``hold``, ``sell``,
            ``strong_sell``).

    Returns:
        The change in bullish share (strong_buy + buy) / total between the
        newest snapshot and the 4th-newest (3 months back), in [−1, 1].
        None when fewer than 2 usable snapshots exist.
    """
    usable = [
        snapshot for snapshot in history if isinstance(snapshot.get("strong_buy", 0), int | float)
    ]
    if len(usable) < 2:
        return None

    def bullish_share(snapshot: dict[str, int]) -> float | None:
        bullish = float(snapshot.get("strong_buy", 0)) + float(snapshot.get("buy", 0))
        total = sum(
            float(snapshot.get(bucket, 0))
            for bucket in (
                "strong_buy",
                "buy",
                "hold",
                "sell",
                "strong_sell",
            )
        )
        if total <= 0:
            return None
        return bullish / total

    latest = bullish_share(usable[0])
    quarter_ago = bullish_share(usable[min(3, len(usable) - 1)])
    if latest is None or quarter_ago is None:
        return None
    return latest - quarter_ago


def _consensus_score(consensus: float) -> float:
    """Map a 1–5 consensus rating to 0–100 (5 = best)."""
    clamped = min(max(consensus, _CONSENSUS_MIN), _CONSENSUS_MAX)
    return (clamped - _CONSENSUS_MIN) / (_CONSENSUS_MAX - _CONSENSUS_MIN) * 100.0


def compute_analyst_pillar(
    *,
    implied_upside: float | None,
    consensus: float | None,
    revision_trend: float | None,
    analyst_count: int | None,
    upside_cross_section: list[float],
    consensus_cross_section: list[float],
    revision_cross_section: list[float],
    breadth_cross_section: list[int],
) -> PillarResult:
    """Blend the four analyst components (design §6.5).

    Args:
        implied_upside: (mean target − price) / price; None when targets
            are unavailable.
        consensus: Mean rating on the 1–5 scale.
        revision_trend: From :func:`revision_trend_from_history`.
        analyst_count: Number of covering analysts.
        upside_cross_section: Universe upside values for percentile ranking.
        consensus_cross_section: Universe consensus ratings.
        revision_cross_section: Universe revision trends.
        breadth_cross_section: Universe analyst counts.

    Returns:
        A :class:`PillarResult`; missing targets re-normalize the blend,
        and no components at all is N/A with reason.
    """
    components: list[tuple[float, float]] = []
    used: list[str] = []

    if implied_upside is not None and len(upside_cross_section) >= 2:
        components.append(
            (_W_UPSIDE, percentile_normalize(upside_cross_section, float(implied_upside)))
        )
        used.append("implied_upside")
    if consensus is not None:
        # Consensus is an absolute 1–5 scale, not cross-sectional.
        components.append((_W_CONSENSUS, _consensus_score(float(consensus))))
        used.append("consensus")
    if revision_trend is not None and len(revision_cross_section) >= 2:
        components.append(
            (_W_REVISION, percentile_normalize(revision_cross_section, float(revision_trend)))
        )
        used.append("revision_trend")
    if analyst_count is not None and len(breadth_cross_section) >= 2:
        components.append(
            (
                _W_BREADTH,
                percentile_normalize(
                    [float(count) for count in breadth_cross_section], float(analyst_count)
                ),
            )
        )
        used.append("breadth")

    if not components:
        return PillarResult(
            score=None,
            is_na=True,
            detail={"reason": "no analyst coverage data available"},
        )

    total_weight = sum(weight for weight, _ in components)
    score = round(sum(value * weight / total_weight for weight, value in components), 2)
    return PillarResult(
        score=score,
        detail={
            "components": used,
            "renormalized": len(components) < 4,
            "low_breadth": analyst_count is not None and analyst_count < _LOW_BREADTH,
            "analyst_count": analyst_count,
        },
    )
