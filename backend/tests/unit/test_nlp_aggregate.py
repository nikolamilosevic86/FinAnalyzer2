"""Company sentiment aggregation tests (P4.4, design §6.4).

Pillar-4 inputs from scored news:

- **Recency-weighted mean** document sentiment (half-life 14 days).
- **Sentiment momentum**: 7-day mean − 30-day mean.
- **Aspect profile**: per-aspect weighted means; litigation/regulatory
  negatives weighted higher (risk flag).
- **Volume anomaly**: article-count z-score (coverage spikes).
- **No news** → neutral 50 with a "low coverage" flag, never a fake
  score.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.nlp.aggregate import (
    HALF_LIFE_DAYS,
    LITIGATION_ASPECT,
    VOLUME_ANOMALY_THRESHOLD,
    AggregatedSentiment,
    aggregate_company_sentiment,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _scored_item(
    *,
    days_ago: float,
    doc_score: float,
    aspects: list[dict[str, float]] | None = None,
) -> dict[str, object]:
    """One scored news item in the shape the worker persists."""
    return {
        "published_at": _NOW - timedelta(days=days_ago),
        "doc_score": doc_score,
        "aspects": aspects or [],
    }


# ---------------------------------------------------------------------------
# Recency-weighted mean
# ---------------------------------------------------------------------------


def test_recency_weighted_mean_half_life_14d() -> None:
    """A 14-day-old item weighs half of a today's item (half-life 14 d).

    Two items: today at +0.8, 14 days ago at −0.8. Weights: 1.0 and 0.5.
    Weighted mean = (0.8·1.0 + (−0.8)·0.5) / 1.5 = 0.2667.
    """
    items = [
        _scored_item(days_ago=0.0, doc_score=0.8),
        _scored_item(days_ago=14.0, doc_score=-0.8),
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.recency_weighted == pytest.approx(0.8 * 1.0 / 1.5 - 0.8 * 0.5 / 1.5)


def test_half_life_constant_documented() -> None:
    """The half-life is 14 days (design §6.4)."""
    assert HALF_LIFE_DAYS == 14


def test_old_news_decays_to_near_zero_weight() -> None:
    """News older than several half-lives barely moves the mean."""
    items = [
        _scored_item(days_ago=0.0, doc_score=0.5),
        _scored_item(days_ago=140.0, doc_score=-1.0),  # 10 half-lives
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    # The old item's weight is 2^-10 ≈ 0.001 — the mean stays positive.
    assert result.recency_weighted > 0.4


def test_equal_recent_news_averages() -> None:
    """Items at the exact same timestamp weigh equally (plain average)."""
    same_time = _NOW - timedelta(hours=1)
    items = [
        {"published_at": same_time, "doc_score": 0.6, "aspects": []},
        {"published_at": same_time, "doc_score": -0.6, "aspects": []},
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.recency_weighted == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# Momentum
# ---------------------------------------------------------------------------


def test_momentum_7d_minus_30d() -> None:
    """Momentum = 7-day mean − prior-band (8–30 day) mean (trend).

    Last week: +0.6, +0.4 → 0.5. The month before: −0.6, −0.4 → −0.5.
    Momentum = 0.5 − (−0.5) = 1.0.
    """
    items = [
        # Last 7 days: positive.
        _scored_item(days_ago=1.0, doc_score=0.6),
        _scored_item(days_ago=3.0, doc_score=0.4),
        # 8–30 days ago: negative.
        _scored_item(days_ago=10.0, doc_score=-0.6),
        _scored_item(days_ago=20.0, doc_score=-0.4),
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.momentum == pytest.approx(1.0)


def test_momentum_needs_both_windows() -> None:
    """With no prior-band (8–30d) history, momentum is None (not a fake 0)."""
    items = [_scored_item(days_ago=1.0, doc_score=0.6)]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.momentum is None


def test_momentum_positive_when_improving() -> None:
    """Improving sentiment → positive momentum."""
    items = [
        _scored_item(days_ago=2.0, doc_score=0.8),
        _scored_item(days_ago=15.0, doc_score=-0.8),
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.momentum is not None and result.momentum > 0


# ---------------------------------------------------------------------------
# Aspect profile
# ---------------------------------------------------------------------------


def test_litigation_negative_weighted_higher() -> None:
    """A litigation negative is flagged as a risk (weighted higher)."""
    items = [
        _scored_item(
            days_ago=1.0,
            doc_score=-0.5,
            aspects=[{"aspect": LITIGATION_ASPECT, "polarity": -0.5, "relevance": 0.9}],
        ),
        _scored_item(
            days_ago=1.0,
            doc_score=-0.5,
            aspects=[{"aspect": "Product", "polarity": -0.5, "relevance": 0.9}],
        ),
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.risk_flag is True


def test_litigation_positive_not_flagged() -> None:
    """A litigation mention that is not negative does not raise the flag."""
    items = [
        _scored_item(
            days_ago=1.0,
            doc_score=0.5,
            aspects=[{"aspect": LITIGATION_ASPECT, "polarity": 0.5, "relevance": 0.9}],
        )
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.risk_flag is False


def test_aspect_profile_means() -> None:
    """Per-aspect recency-weighted means are computed across items.

    Items 0 and 2 days old with polarities 0.8/0.4: weights 1.0 and
    0.5^(2/14) ≈ 0.9057 → weighted mean ≈ 0.6099 (not a plain average —
    the design weights by recency).
    """
    items = [
        _scored_item(
            days_ago=0.0,
            doc_score=0.8,
            aspects=[{"aspect": "Earnings", "polarity": 0.8, "relevance": 0.9}],
        ),
        _scored_item(
            days_ago=2.0,
            doc_score=0.4,
            aspects=[{"aspect": "Earnings", "polarity": 0.4, "relevance": 0.8}],
        ),
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert "Earnings" in result.aspect_profile
    weight_old = 0.5 ** (2.0 / 14.0)
    expected = (0.8 * 1.0 + 0.4 * weight_old) / (1.0 + weight_old)
    assert result.aspect_profile["Earnings"] == pytest.approx(expected)


def test_aspect_balance_component() -> None:
    """The aspect-balance component maps the mean aspect polarity to 0–100."""
    items = [
        _scored_item(
            days_ago=0.0,
            doc_score=1.0,
            aspects=[{"aspect": "Earnings", "polarity": 1.0, "relevance": 1.0}],
        )
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.aspect_balance == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# Volume anomaly
# ---------------------------------------------------------------------------


def test_volume_anomaly_zscore() -> None:
    """A coverage spike produces a z-score above the threshold."""
    # Baseline: 1 article/day for 30 days; today: 10 articles.
    items = [_scored_item(days_ago=float(day), doc_score=0.0) for day in range(1, 31)]
    items.extend(_scored_item(days_ago=0.0, doc_score=0.0) for _ in range(10))
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.volume_zscore is not None
    assert result.volume_zscore > VOLUME_ANOMALY_THRESHOLD


def test_stable_volume_no_anomaly() -> None:
    """Steady coverage → a z-score near zero."""
    items = [_scored_item(days_ago=float(day), doc_score=0.0) for day in range(0, 30)]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.volume_zscore is not None
    assert abs(result.volume_zscore) < VOLUME_ANOMALY_THRESHOLD


def test_volume_threshold_documented() -> None:
    """The anomaly threshold is exported (2σ convention)."""
    assert VOLUME_ANOMALY_THRESHOLD == 2.0


# ---------------------------------------------------------------------------
# Pillar score + low coverage
# ---------------------------------------------------------------------------


def test_no_news_neutral_50_with_low_coverage_flag() -> None:
    """No news → neutral 50 with the low-coverage flag (never fake)."""
    result = aggregate_company_sentiment([], as_of=_NOW)
    assert result.pillar_score == pytest.approx(50.0)
    assert result.low_coverage is True
    assert result.recency_weighted == pytest.approx(0.0)


def test_low_coverage_flag_few_items() -> None:
    """Very few recent items still flag low coverage."""
    items = [_scored_item(days_ago=1.0, doc_score=0.8)]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    assert result.low_coverage is True


def test_pillar_score_blend_weights() -> None:
    """Pillar = 50% recency + 25% momentum + 15% aspect + 10% volume penalty.

    With all components at their neutral/positive references the score
    matches the hand-computed blend.
    """
    # Recency +0.5 → 75 on the 0–100 map; momentum +0.5 → 75;
    # aspect balance 100; volume z 0 → no penalty.
    items = [
        _scored_item(days_ago=1.0, doc_score=0.5),
        _scored_item(days_ago=10.0, doc_score=-0.5),
        _scored_item(
            days_ago=1.0,
            doc_score=0.5,
            aspects=[{"aspect": "Earnings", "polarity": 1.0, "relevance": 1.0}],
        ),
    ]
    result = aggregate_company_sentiment(items, as_of=_NOW)
    expected = 0.5 * 75.0 + 0.25 * 75.0 + 0.15 * 100.0 + 0.10 * 50.0
    assert result.pillar_score == pytest.approx(expected, abs=0.5)


def test_result_shape() -> None:
    """AggregatedSentiment carries every pillar-4 input."""
    result = AggregatedSentiment(
        recency_weighted=0.1,
        momentum=0.2,
        aspect_profile={"Earnings": 0.3},
        aspect_balance=60.0,
        volume_zscore=0.5,
        risk_flag=False,
        low_coverage=False,
        pillar_score=55.0,
        coverage_count=10,
    )
    assert result.coverage_count == 10
    assert result.pillar_score == 55.0


def test_volume_spike_counts_quiet_days_in_the_baseline() -> None:
    """Four 1-article days in a month then 10 today is a spike: zero days are data."""
    items = [_scored_item(days_ago=float(day), doc_score=0.0) for day in (3, 9, 15, 21)]
    items.extend(_scored_item(days_ago=0.0, doc_score=0.0) for _ in range(10))

    result = aggregate_company_sentiment(items, as_of=_NOW)

    assert result.volume_zscore is not None
    assert result.volume_zscore > 4.0
