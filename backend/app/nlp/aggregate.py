"""Company sentiment aggregation (P4.4, design §6.4).

Pillar-4 inputs from scored news (one row per deduped story — the P1.3
dedup guarantees no syndication double-counting):

- **Recency-weighted mean** document sentiment, exponential decay with a
  **14-day half-life**.
- **Sentiment momentum**: 7-day mean − 30-day mean (None without both
  windows — never a fake 0).
- **Aspect profile**: per-aspect recency-weighted mean polarity;
  litigation/regulatory negatives raise the **risk flag**.
- **Volume anomaly**: article-count z-score vs. the trailing 30-day
  baseline; spikes above 2σ are flagged.
- **Pillar score** = 50% recency + 25% momentum + 15% aspect balance +
  10% volume-anomaly penalty, mapped to 0–100. Companies with no recent
  news get a **neutral 50 with the low-coverage flag** — never a fake
  score.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# Recency half-life (design §6.4): 14 days.
HALF_LIFE_DAYS = 14.0

# Momentum windows (design §6.4): 7-day mean − 30-day mean.
_MOMENTUM_SHORT_DAYS = 7
_MOMENTUM_LONG_DAYS = 30

# Volume-anomaly baseline window and threshold (2σ convention).
_VOLUME_BASELINE_DAYS = 30
VOLUME_ANOMALY_THRESHOLD = 2.0

# Litigation/regulatory negatives are weighted higher (risk flag).
LITIGATION_ASPECT = "Litigation/Regulatory"

# Pillar blend weights (design §6.4).
_W_RECENCY = 0.50
_W_MOMENTUM = 0.25
_W_ASPECT = 0.15
_W_VOLUME = 0.10

# Low-coverage threshold: fewer recent items than this flags coverage.
_LOW_COVERAGE_MIN_ITEMS = 3

# Sentiment → 0–100 map: 0 → 50, +1 → 100, −1 → 0.
_SENTIMENT_SCALE = 50.0


@dataclass(frozen=True)
class AggregatedSentiment:
    """Pillar-4 inputs for one company (design §6.4)."""

    recency_weighted: float  # in [−1, +1]
    momentum: float | None  # 7d mean − 30d mean; None without both windows
    aspect_profile: dict[str, float]  # aspect → weighted mean polarity
    aspect_balance: float  # 0–100 (50 = neutral)
    volume_zscore: float | None  # article-count z-score vs 30-day baseline
    risk_flag: bool  # litigation/regulatory negative present
    low_coverage: bool  # too few recent items for a real signal
    pillar_score: float  # 0–100
    coverage_count: int


def _recency_weight(published_at: datetime, as_of: datetime) -> float:
    """Exponential recency weight: 0.5^(age_days / half_life)."""
    age_days = max((as_of - published_at).total_seconds() / 86400.0, 0.0)
    return float(0.5 ** (age_days / HALF_LIFE_DAYS))


def _weighted_mean(
    items: list[dict[str, Any]],
    as_of: datetime,
    *,
    value_key: str,
) -> float:
    """Recency-weighted mean of a numeric key over the items."""
    total_weight = 0.0
    total_value = 0.0
    for item in items:
        weight = _recency_weight(item["published_at"], as_of)
        total_weight += weight
        total_value += float(item[value_key]) * weight
    if total_weight == 0:
        return 0.0
    return total_value / total_weight


def _window_mean(
    items: list[dict[str, Any]],
    as_of: datetime,
    *,
    min_age_days: float = 0.0,
    max_age_days: float,
) -> float | None:
    """Plain mean doc_score over items in the age band; None when empty."""
    upper = as_of - timedelta(days=min_age_days)
    lower = as_of - timedelta(days=max_age_days)
    values = [float(item["doc_score"]) for item in items if lower <= item["published_at"] < upper]
    if not values:
        return None
    return float(sum(values) / len(values))


def _aspect_profile(
    items: list[dict[str, Any]],
    as_of: datetime,
) -> dict[str, float]:
    """Per-aspect recency-weighted mean polarity."""
    weighted: dict[str, tuple[float, float]] = {}  # aspect → (sum, weight)
    for item in items:
        weight = _recency_weight(item["published_at"], as_of)
        for aspect in item.get("aspects", []):
            name = aspect["aspect"]
            total, total_weight = weighted.get(name, (0.0, 0.0))
            weighted[name] = (
                total + float(aspect["polarity"]) * weight,
                total_weight + weight,
            )
    return {
        name: total / total_weight
        for name, (total, total_weight) in weighted.items()
        if total_weight > 0
    }


_VOLUME_MIN_SD = 1.0


def _volume_zscore(items: list[dict[str, Any]], as_of: datetime) -> float | None:
    """Article-count z-score of today vs. the previous 30 calendar days.

    The baseline counts every calendar day, including days without articles
    (leaving them out inflates the mean and hides spikes), and excludes today.
    None when fewer than two days of the window had any article.
    """
    today = as_of.date()
    first = today - timedelta(days=_VOLUME_BASELINE_DAYS)
    per_day: dict[Any, int] = {}
    for item in items:
        day = item["published_at"].date()
        if first <= day <= today:
            per_day[day] = per_day.get(day, 0) + 1
    if len(per_day) < 2:
        return None
    baseline = [per_day.get(first + timedelta(days=i), 0) for i in range(_VOLUME_BASELINE_DAYS)]
    mean = sum(baseline) / len(baseline)
    sd = (sum((c - mean) ** 2 for c in baseline) / len(baseline)) ** 0.5
    # Floor the spread at one article/day: a perfectly flat baseline must still let a
    # real spike register, and tiny spreads must not turn one extra article into 5σ.
    return float((per_day.get(today, 0) - mean) / max(sd, _VOLUME_MIN_SD))


def aggregate_company_sentiment(
    items: list[dict[str, Any]],
    *,
    as_of: datetime,
) -> AggregatedSentiment:
    """Aggregate scored news into the pillar-4 inputs (design §6.4).

    Args:
        items: Scored news items — dicts with ``published_at`` (aware
            datetime), ``doc_score`` (−1..+1), and optional ``aspects``
            (list of ``{aspect, polarity, relevance}``), as persisted by
            the P4.3 worker.
        as_of: The aggregation timestamp (the scoring run's clock).

    Returns:
        An :class:`AggregatedSentiment`; no news → neutral 50 with the
        low-coverage flag (never a fabricated score).
    """
    if not items:
        return AggregatedSentiment(
            recency_weighted=0.0,
            momentum=None,
            aspect_profile={},
            aspect_balance=50.0,
            volume_zscore=None,
            risk_flag=False,
            low_coverage=True,
            pillar_score=50.0,
            coverage_count=0,
        )

    recency = _weighted_mean(items, as_of, value_key="doc_score")
    # Momentum = 7-day mean − prior-band (8–30 day) mean: the trend of
    # the last week against the month before it. Both bands must have
    # items, else the momentum is undefined (None, never a fake 0).
    short = _window_mean(items, as_of, max_age_days=_MOMENTUM_SHORT_DAYS)
    long = _window_mean(
        items,
        as_of,
        min_age_days=_MOMENTUM_SHORT_DAYS,
        max_age_days=_MOMENTUM_LONG_DAYS,
    )
    momentum = None if short is None or long is None else short - long

    profile = _aspect_profile(items, as_of)
    aspect_balance = (
        50.0 + _SENTIMENT_SCALE * (sum(profile.values()) / len(profile)) if profile else 50.0
    )

    risk_flag = any(
        aspect["aspect"] == LITIGATION_ASPECT and float(aspect["polarity"]) < 0
        for item in items
        for aspect in item.get("aspects", [])
    )

    volume_z = _volume_zscore(items, as_of)
    # Volume-anomaly penalty: a spike above 2σ reduces the score toward
    # neutral (spikes are ambiguous — often negative events).
    volume_component = 50.0
    if volume_z is not None and volume_z > VOLUME_ANOMALY_THRESHOLD:
        volume_component = max(0.0, 50.0 - (volume_z - VOLUME_ANOMALY_THRESHOLD) * 10.0)

    recent_count = sum(
        1 for item in items if item["published_at"] >= as_of - timedelta(days=_MOMENTUM_SHORT_DAYS)
    )
    low_coverage = recent_count < _LOW_COVERAGE_MIN_ITEMS

    recency_component = 50.0 + _SENTIMENT_SCALE * recency
    momentum_component = 50.0 if momentum is None else 50.0 + _SENTIMENT_SCALE * momentum
    pillar = (
        _W_RECENCY * recency_component
        + _W_MOMENTUM * momentum_component
        + _W_ASPECT * aspect_balance
        + _W_VOLUME * volume_component
    )

    return AggregatedSentiment(
        recency_weighted=recency,
        momentum=momentum,
        aspect_profile=profile,
        aspect_balance=aspect_balance,
        volume_zscore=volume_z,
        risk_flag=risk_flag,
        low_coverage=low_coverage,
        pillar_score=round(min(max(pillar, 0.0), 100.0), 2),
        coverage_count=len(items),
    )
