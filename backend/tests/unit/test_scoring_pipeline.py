"""Scoring pipeline tests (design §5.3 job 7, §6).

Pure pillar assembly from loaded per-ticker inputs — no I/O. The job
wrapper that loads inputs from the DB and publishes the run is covered in
``tests/test_scoring_job.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.scoring.pipeline import (
    AnalystInputs,
    TickerInputs,
    compute_pillar_scores,
    consensus_from_distribution,
    risk_band,
)

_AS_OF = datetime(2026, 12, 22, tzinfo=UTC)


def _statements(ni: float, equity: float) -> dict[str, dict[str, float]]:
    return {
        "NetIncomeLoss": {"current": ni, "prior": ni * 0.9},
        "Assets": {"current": 1000.0, "prior": 950.0},
        "StockholdersEquity": {"current": equity, "prior": equity},
        "NetCashProvidedByUsedInOperatingActivities": {"current": ni * 1.2, "prior": ni},
        "Revenues": {"current": 800.0, "prior": 700.0},
        "GrossProfit": {"current": 400.0, "prior": 330.0},
        "AssetsCurrent": {"current": 300.0, "prior": 280.0},
        "LiabilitiesCurrent": {"current": 150.0, "prior": 150.0},
    }


def _inputs(ticker: str, pe: float, eps: float, price: float, ni: float) -> TickerInputs:
    return TickerInputs(
        ticker=ticker,
        sector="Technology",
        currency="USD",
        fundamentals={"pe_ratio": pe, "pb_ratio": pe / 3, "ps_ratio": pe / 5, "eps_ttm": eps},
        price=price,
        statements=_statements(ni, equity=500.0),
    )


def test_pipeline_scores_value_graham_and_quality_from_inputs() -> None:
    """Fundamentals + price + statements yield value, graham and quality pillars."""
    universe = [
        _inputs("CHEAP", pe=10.0, eps=5.0, price=40.0, ni=120.0),
        _inputs("MID", pe=20.0, eps=4.0, price=80.0, ni=80.0),
        _inputs("RICH", pe=40.0, eps=2.0, price=160.0, ni=20.0),
    ]

    result = compute_pillar_scores(universe, bond_yield_y=None, as_of=_AS_OF)

    cheap = result.pillar_scores["CHEAP"]
    rich = result.pillar_scores["RICH"]
    for pillar in ("value", "graham", "quality"):
        assert cheap[pillar] is not None, pillar
        assert rich[pillar] is not None, pillar
    assert cheap["value"] > rich["value"]  # lower multiples score higher
    assert cheap["graham"] > rich["graham"]  # bigger margin of safety
    assert cheap["quality"] > rich["quality"]  # higher ROE
    # The Graham raw inputs are kept for the valuation_graham table (§6.6).
    assert result.graham["CHEAP"]["intrinsic_v"] > 0


def test_ticker_without_any_data_has_no_fabricated_pillars() -> None:
    """A name with no inputs gets None pillars (N/A), never zeros."""
    empty = TickerInputs(ticker="NODATA", sector=None, currency="USD")

    result = compute_pillar_scores(
        [empty, _inputs("A", 10.0, 5.0, 40.0, 100.0)], bond_yield_y=4.4, as_of=_AS_OF
    )

    scores = result.pillar_scores["NODATA"]
    assert scores["value"] is None
    assert scores["graham"] is None
    assert scores["quality"] is None
    assert scores["analysts"] is None
    assert scores["ml"] is None


def test_sentiment_pillar_uses_news_aggregation() -> None:
    """Positive recent news lifts the sentiment pillar above neutral."""
    news = [
        {"published_at": _AS_OF - timedelta(days=day), "doc_score": 0.8, "aspects": []}
        for day in range(5)
    ]
    upbeat = TickerInputs(ticker="UP", sector=None, currency="USD", sentiment_items=news)

    result = compute_pillar_scores([upbeat], bond_yield_y=None, as_of=_AS_OF)

    sentiment = result.pillar_scores["UP"]["sentiment"]
    assert sentiment is not None and sentiment > 50.0


def test_analyst_pillar_from_distribution_and_targets() -> None:
    """Rating distribution + mean target produce an analyst pillar score."""
    bullish = AnalystInputs(
        distribution_history=[{"strong_buy": 10, "buy": 5, "hold": 1, "sell": 0, "strong_sell": 0}],
        mean_target=150.0,
        analyst_count=16,
    )
    bearish = AnalystInputs(
        distribution_history=[{"strong_buy": 0, "buy": 1, "hold": 5, "sell": 6, "strong_sell": 4}],
        mean_target=90.0,
        analyst_count=16,
    )
    universe = [
        TickerInputs(ticker="BULL", sector=None, currency="USD", price=100.0, analyst=bullish),
        TickerInputs(ticker="BEAR", sector=None, currency="USD", price=100.0, analyst=bearish),
    ]

    result = compute_pillar_scores(universe, bond_yield_y=None, as_of=_AS_OF)

    bull = result.pillar_scores["BULL"]["analysts"]
    bear = result.pillar_scores["BEAR"]["analysts"]
    assert bull is not None and bear is not None
    assert bull > bear


def test_ml_pillar_from_stored_model_probabilities() -> None:
    """Stored model probabilities become the cross-sectional ML pillar."""
    universe = [
        TickerInputs(
            ticker="HI", sector=None, currency="USD", ml_probabilities={"random_forest": 0.8}
        ),
        TickerInputs(
            ticker="LO", sector=None, currency="USD", ml_probabilities={"random_forest": 0.2}
        ),
    ]

    result = compute_pillar_scores(universe, bond_yield_y=None, as_of=_AS_OF)

    assert result.pillar_scores["HI"]["ml"] == 75.0
    assert result.pillar_scores["LO"]["ml"] == 25.0


def test_consensus_from_distribution_maps_to_1_to_5_scale() -> None:
    """All strong-buy → 5; all strong-sell → 1; empty → None."""
    assert consensus_from_distribution({"strong_buy": 3}) == 5.0
    assert consensus_from_distribution({"strong_sell": 2}) == 1.0
    assert consensus_from_distribution({"buy": 1, "hold": 1}) == 3.5
    assert consensus_from_distribution({}) is None


@pytest.mark.parametrize(
    ("vol", "band"),
    [(0.10, "Low"), (0.199, "Low"), (0.20, "Moderate"), (0.35, "Moderate"), (0.36, "High")],
)
def test_risk_band_thresholds(vol: float, band: str) -> None:
    """Design §4.2: Low < 20% ≤ Moderate ≤ 35% < High."""
    assert risk_band(vol) == band


def test_risk_band_none_without_volatility() -> None:
    """No volatility → no band (N/A in the UI, never a default)."""
    assert risk_band(None) is None


def test_value_multiples_derived_from_statements_when_snapshot_missing() -> None:
    """No fundamentals snapshot: P/E, P/S and P/B derive from statements + price."""

    def derived(ticker: str, price: float) -> TickerInputs:
        statements = _statements(ni=100.0, equity=500.0)
        statements["EarningsPerShareDiluted"] = {"current": 2.0, "prior": 1.8}
        return TickerInputs(
            ticker=ticker, sector=None, currency="USD", price=price, statements=statements
        )

    result = compute_pillar_scores(
        [derived("LOW", 20.0), derived("HIGH", 60.0)], bond_yield_y=None, as_of=_AS_OF
    )

    low = result.pillar_scores["LOW"]["value"]
    high = result.pillar_scores["HIGH"]["value"]
    assert low is not None and high is not None
    assert low > high
    # P/E = price / diluted EPS.
    assert result.metrics["LOW"]["pe_ratio"] == 10.0


def test_risk_metrics_reported_per_ticker() -> None:
    """Annualized volatility + dividend yield + risk band travel with the result."""
    name = TickerInputs(
        ticker="VOL",
        sector=None,
        currency="USD",
        fundamentals={"dividend_yield": 0.02},
        volatility=0.42,
    )

    result = compute_pillar_scores([name], bond_yield_y=None, as_of=_AS_OF)

    assert result.metrics["VOL"]["annualized_vol"] == 0.42
    assert result.metrics["VOL"]["dividend_yield"] == 0.02
    assert result.metrics["VOL"]["risk_band"] == "High"
