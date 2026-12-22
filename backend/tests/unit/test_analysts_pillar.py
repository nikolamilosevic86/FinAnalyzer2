"""Analyst consensus pillar tests (P2.5, design §6.5).

Blend: implied upside 40%, consensus 30%, revision trend 20%, breadth
10%. Missing targets drop the implied-upside component and re-normalize;
low breadth (< 5 analysts) is flagged.
"""

from __future__ import annotations

from app.scoring.pillars.analysts import compute_analyst_pillar


def test_blend_weights_40_30_20_10() -> None:
    """Full inputs → 40/30/20/10 blend of the four components."""
    result = compute_analyst_pillar(
        implied_upside=0.2,  # +20% to target
        consensus=4.0,  # buy-ish (1–5)
        revision_trend=0.5,  # improving
        analyst_count=20,
        upside_cross_section=[0.2, 0.0, -0.1],
        consensus_cross_section=[4.0, 3.0, 2.0],
        revision_cross_section=[0.5, 0.0, -0.5],
        breadth_cross_section=[20, 10, 5],
    )
    # Cross-sectional components are best-in-section → 83.33 (midpoint of 3);
    # consensus is absolute 1–5: 4.0 → (4−1)/4·100 = 75.
    expected = round(
        0.4 * 83.33333333333333 + 0.3 * 75.0 + 0.2 * 83.33333333333333 + 0.1 * 83.33333333333333,
        2,
    )
    assert result.score == expected
    assert result.detail["renormalized"] is False


def test_low_breadth_flagged_under_5_analysts() -> None:
    """Fewer than 5 analysts → low_breadth flag (§6.5)."""
    result = compute_analyst_pillar(
        implied_upside=0.2,
        consensus=4.0,
        revision_trend=0.5,
        analyst_count=3,
        upside_cross_section=[0.2, 0.0, -0.1],
        consensus_cross_section=[4.0, 3.0, 2.0],
        revision_cross_section=[0.5, 0.0, -0.5],
        breadth_cross_section=[20, 10, 3],
    )
    assert result.detail["low_breadth"] is True


def test_missing_targets_degrades_gracefully() -> None:
    """No targets → implied-upside dropped, weights re-normalized (§6.5)."""
    result = compute_analyst_pillar(
        implied_upside=None,
        consensus=4.0,
        revision_trend=0.5,
        analyst_count=20,
        upside_cross_section=[0.2, 0.0, -0.1],
        consensus_cross_section=[4.0, 3.0, 2.0],
        revision_cross_section=[0.5, 0.0, -0.5],
        breadth_cross_section=[20, 10, 5],
    )
    assert result.score is not None
    assert result.detail["renormalized"] is True
    assert "implied_upside" not in result.detail["components"]


def test_revision_trend_from_finnhub_history() -> None:
    """Revision trend computed from the recommendation history list.

    Finnhub returns newest-first monthly snapshots; the trend is the
    change in (buy + strong_buy) share between the latest and 3-months-ago
    snapshots, normalized to [−1, 1].
    """
    from app.scoring.pillars.analysts import revision_trend_from_history

    history = [
        {"strong_buy": 15, "buy": 20, "hold": 10, "sell": 2, "strong_sell": 1},
        {"strong_buy": 12, "buy": 20, "hold": 12, "sell": 3, "strong_sell": 1},
        {"strong_buy": 10, "buy": 18, "hold": 15, "sell": 4, "strong_sell": 1},
        {"strong_buy": 8, "buy": 16, "hold": 18, "sell": 5, "strong_sell": 2},
    ]
    trend = revision_trend_from_history(history)
    # Latest share: 35/48; 3m-ago share: 24/49 → improving → positive.
    assert trend is not None
    assert trend > 0


def test_revision_trend_needs_history() -> None:
    """Fewer than 2 snapshots → None (no fabricated trend)."""
    from app.scoring.pillars.analysts import revision_trend_from_history

    assert revision_trend_from_history([]) is None
    assert revision_trend_from_history([{"strong_buy": 1, "buy": 1}]) is None


def test_no_components_is_na() -> None:
    """Nothing available at all → N/A with reason."""
    result = compute_analyst_pillar(
        implied_upside=None,
        consensus=None,
        revision_trend=None,
        analyst_count=None,
        upside_cross_section=[],
        consensus_cross_section=[],
        revision_cross_section=[],
        breadth_cross_section=[],
    )
    assert result.score is None
    assert result.is_na is True
