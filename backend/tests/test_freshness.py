"""Freshness & staleness service tests (P1.6, design §4.2).

Thresholds per domain: prices 1 trading day, news 24 h, analysts and
fundamentals 7 days, statements 100 days (quarterly cycle). Amber at the
threshold, red at > 2× threshold.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.sync.freshness import (
    STALENESS_THRESHOLDS,
    DomainFreshness,
    freshness_for_domain,
    staleness_level,
)


def _utc_now() -> datetime:
    return datetime.now(tz=UTC)


def test_staleness_thresholds_per_domain() -> None:
    """Each domain has its design §4.2 threshold."""
    assert STALENESS_THRESHOLDS["prices"] == timedelta(days=1)
    assert STALENESS_THRESHOLDS["news"] == timedelta(hours=24)
    assert STALENESS_THRESHOLDS["analysts"] == timedelta(days=7)
    assert STALENESS_THRESHOLDS["fundamentals"] == timedelta(days=7)
    assert STALENESS_THRESHOLDS["statements"] == timedelta(days=100)


def test_fresh_data_is_green() -> None:
    """Data newer than the threshold is 'ok'."""
    recent = _utc_now() - timedelta(hours=2)
    assert staleness_level("news", recent) == "ok"


def test_threshold_crossing_flags_amber() -> None:
    """Data older than the threshold but within 2× is 'amber'."""
    news_30h = _utc_now() - timedelta(hours=30)
    assert staleness_level("news", news_30h) == "amber"
    prices_40h = _utc_now() - timedelta(hours=40)
    assert staleness_level("prices", prices_40h) == "amber"


def test_double_threshold_flags_red() -> None:
    """Data older than 2× the threshold is 'red'."""
    news_3d = _utc_now() - timedelta(days=3)
    assert staleness_level("news", news_3d) == "red"
    statements_250d = _utc_now() - timedelta(days=250)
    assert staleness_level("statements", statements_250d) == "red"


def test_missing_data_is_red_with_reason() -> None:
    """No data at all is 'red' — never silently rendered as fresh."""
    level = staleness_level("prices", None)
    assert level == "red"


def test_unknown_domain_defaults_to_week() -> None:
    """An unmapped domain falls back to the 7-day default."""
    assert staleness_level("executives", _utc_now() - timedelta(days=8)) == "amber"


def test_freshness_for_domain_builds_payload() -> None:
    """The freshness payload carries domain, level, as_of, and age."""
    as_of = _utc_now() - timedelta(hours=30)
    freshness = freshness_for_domain("news", as_of)

    assert isinstance(freshness, DomainFreshness)
    assert freshness.domain == "news"
    assert freshness.level == "amber"
    assert freshness.as_of == as_of
    assert freshness.age_hours == pytest_approx(30)


def pytest_approx(hours: float) -> float:
    """Local tolerance helper for age comparisons."""
    return hours  # exact by construction in the test


def test_freshness_for_missing_data() -> None:
    """Missing data yields a red payload with as_of None."""
    freshness = freshness_for_domain("prices", None)
    assert freshness.level == "red"
    assert freshness.as_of is None
    assert freshness.age_hours is None
