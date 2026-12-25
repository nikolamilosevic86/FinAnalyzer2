"""Feature builder tests (features-v2, design §6.1): point-in-time, split-consistent panels.

A monthly training row dated ``t`` may only use what the market knew at ``t``:

- a fact is visible only once its first 10-K was filed (``filed_on`` ≤ t), and stale
  facts (fiscal year ended > 550 days before t) are dropped;
- per-share values (price, EPS, book value per share) are on the share basis of ``t``
  — a split that happened later must not change them (that would leak the future);
- missing inputs stay ``None`` (NaN for the model), never 0;
- the training population is point-in-time: S&P 500 members on the date only.
"""

from __future__ import annotations

import math
from datetime import date

import pytest
from app.ml.features import (
    FEATURE_COLUMNS,
    FEATURE_SET_VERSION,
    PAPER_FEATURES,
    Fact,
    FeatureBuildError,
    MonthlyBar,
    SplitEvent,
    TickerData,
    build_feature_matrix,
    build_ticker_panel,
)


def _bars(start_year: int, months: int, *, price: float = 100.0, growth: float = 0.01) -> list:
    bars = []
    for i in range(months):
        year, month = start_year + i // 12, i % 12 + 1
        value = price * (1 + growth) ** i
        bars.append(
            MonthlyBar(
                month=date(year, month, 1), close=value, adj_close=value, high=value, dividend=0.0
            )
        )
    return bars


def _facts(year: int, *, filed: date, **values: float) -> list[Fact]:
    end = date(year, 12, 31)
    return [Fact(concept, end, value, filed) for concept, value in values.items()]


_BASE = {
    "revenue": 1_000.0,
    "net_income": 100.0,
    "equity": 500.0,
    "assets": 2_000.0,
    "ocf": 150.0,
    "wavg_shares": 10.0,
}


def _ticker(
    *, facts: list[Fact], splits: list[SplitEvent] | None = None, added: date | None = None
) -> TickerData:
    return TickerData(
        ticker="AAA",
        bars=_bars(2018, 60, growth=0.0),
        splits=splits or [],
        facts=facts,
        sp500_added=added,
    )


def _row(data: TickerData, month: date):
    rows = build_ticker_panel(data, start=date(2019, 1, 1))
    return next(r for r in rows if r.as_of.replace(day=1) == month)


def test_feature_set_is_versioned_and_starts_with_the_paper_features() -> None:
    assert FEATURE_SET_VERSION == "features-v2"
    assert FEATURE_COLUMNS[: len(PAPER_FEATURES)] == PAPER_FEATURES
    assert len(set(FEATURE_COLUMNS)) == len(FEATURE_COLUMNS)


def test_a_fact_is_invisible_before_its_filing_date() -> None:
    facts = _facts(2019, filed=date(2020, 1, 15), **_BASE) + _facts(
        2020, filed=date(2021, 3, 10), **{**_BASE, "net_income": 300.0}
    )
    data = _ticker(facts=facts)

    february = _row(data, date(2021, 2, 1)).features
    march = _row(data, date(2021, 3, 1)).features

    assert february["roa"] == pytest.approx(100.0 / 2_000.0)
    assert march["roa"] == pytest.approx(300.0 / 2_000.0)


def test_facts_older_than_the_staleness_window_are_dropped() -> None:
    data = _ticker(facts=_facts(2018, filed=date(2019, 2, 1), **_BASE))

    fresh = _row(data, date(2019, 6, 1)).features
    stale = _row(data, date(2020, 8, 1)).features

    assert fresh["roa"] is not None
    assert stale["roa"] is None
    assert stale["market_cap_log"] is None


def test_per_share_values_use_the_share_basis_of_the_feature_date() -> None:
    """A 4-for-1 split in 2022 must not change features dated in 2021."""
    split = SplitEvent(date(2022, 6, 15), 4.0)
    # Stored closes are split-adjusted to today's basis: 25 today = 100 before the split.
    data = TickerData(
        ticker="AAA",
        bars=[MonthlyBar(b.month, 25.0, 25.0, 25.0, 0.0) for b in _bars(2018, 60, growth=0.0)],
        splits=[split],
        facts=_facts(2020, filed=date(2021, 2, 1), **_BASE),
        sp500_added=None,
    )

    before = _row(data, date(2021, 6, 1)).features

    assert before["price_log"] == pytest.approx(math.log(100.0))
    assert before["eps"] == pytest.approx(100.0 / 10.0)
    assert before["book_value_per_share"] == pytest.approx(500.0 / 10.0)
    assert before["market_cap_log"] == pytest.approx(math.log(100.0 * 10.0))
    assert before["pe_ratio"] == pytest.approx(1_000.0 / 100.0)


def test_cover_shares_are_preferred_and_moved_to_the_feature_dates_basis() -> None:
    facts = _facts(2020, filed=date(2021, 2, 1), **_BASE) + [
        Fact("cover_shares", date(2021, 1, 20), 20.0, date(2021, 2, 1))
    ]
    data = TickerData(
        ticker="AAA",
        bars=[MonthlyBar(b.month, 50.0, 50.0, 50.0, 0.0) for b in _bars(2018, 60, growth=0.0)],
        splits=[SplitEvent(date(2021, 9, 1), 2.0)],
        facts=facts,
        sp500_added=None,
    )

    before_split = _row(data, date(2021, 6, 1)).features
    after_split = _row(data, date(2021, 12, 1)).features

    # Before the split: 20 shares at 100 (= 50 on today's basis × 2).
    assert before_split["market_cap_log"] == pytest.approx(math.log(2_000.0))
    # After the split: 40 shares at 50 — the same company value.
    assert after_split["market_cap_log"] == pytest.approx(math.log(2_000.0))


def test_missing_inputs_stay_none_never_zero() -> None:
    data = _ticker(facts=_facts(2020, filed=date(2021, 2, 1), **_BASE))

    features = _row(data, date(2021, 6, 1)).features

    assert features["gross_margin"] is None
    assert features["altman_z"] is None
    assert features["current_ratio"] is None
    assert features["rev_growth"] is None  # no prior fiscal year


def test_growth_compares_with_the_prior_fiscal_year() -> None:
    facts = _facts(2019, filed=date(2020, 2, 1), **_BASE) + _facts(
        2020, filed=date(2021, 2, 1), **{**_BASE, "revenue": 1_200.0, "wavg_shares": 11.0}
    )
    features = _row(_ticker(facts=facts), date(2021, 6, 1)).features

    assert features["rev_growth"] == pytest.approx(0.2)
    assert features["share_issuance"] == pytest.approx(0.1)
    assert features["roa_change"] == pytest.approx(0.0)


def test_gross_profit_falls_back_to_revenue_minus_cost_of_revenue() -> None:
    facts = _facts(2020, filed=date(2021, 2, 1), **_BASE, cost_of_revenue=600.0)
    features = _row(_ticker(facts=facts), date(2021, 6, 1)).features

    assert features["gross_margin"] == pytest.approx(0.4)
    assert features["gp_assets"] == pytest.approx(400.0 / 2_000.0)


def test_price_features_skip_the_latest_month_for_momentum() -> None:
    data = TickerData("AAA", _bars(2018, 60, growth=0.01), [], [], None)
    rows = build_ticker_panel(data, start=date(2019, 1, 1))
    row = next(r for r in rows if r.as_of.replace(day=1) == date(2021, 1, 1))

    assert row.features["mom_12_1"] == pytest.approx(1.01**11 - 1)
    assert row.features["mom_1"] == pytest.approx(0.01)
    assert row.features["vol_12"] == pytest.approx(0.0, abs=1e-12)


def test_dividend_yield_is_the_trailing_year_of_cash_over_price() -> None:
    bars = [
        MonthlyBar(b.month, 100.0, 100.0, 100.0, 1.0 if b.month.month in (3, 9) else 0.0)
        for b in _bars(2018, 60, growth=0.0)
    ]
    features = _row(TickerData("AAA", bars, [], [], None), date(2021, 6, 1)).features

    assert features["dividend_yield"] == pytest.approx(0.02)


def test_forward_return_is_twelve_months_of_adjusted_close() -> None:
    rows = build_ticker_panel(
        TickerData("AAA", _bars(2018, 60, growth=0.01), [], [], None), start=date(2019, 1, 1)
    )
    first = rows[0]

    assert first.forward_return == pytest.approx(1.01**12 - 1)
    assert rows[-1].forward_return is None  # the next 12 months have not happened yet


def test_a_missing_month_twelve_months_ahead_leaves_no_forward_return() -> None:
    bars = _bars(2018, 60, growth=0.01)
    start_month = bars[25].month
    del bars[37]
    rows = build_ticker_panel(TickerData("AAA", bars, [], [], None), start=date(2019, 1, 1))
    row = next(r for r in rows if r.as_of.replace(day=1) == start_month)

    assert row.forward_return is None


def test_the_feature_date_is_capped_at_today_for_the_running_month() -> None:
    rows = build_ticker_panel(
        TickerData("AAA", _bars(2018, 60), [], [], None),
        start=date(2022, 12, 1),
        today=date(2022, 12, 20),
    )

    assert rows[-1].as_of == date(2022, 12, 20)


def test_training_population_is_sp500_membership_at_the_date() -> None:
    data = _ticker(facts=_facts(2020, filed=date(2021, 2, 1), **_BASE), added=date(2021, 5, 10))

    assert not _row(data, date(2021, 4, 1)).in_training_population
    assert _row(data, date(2021, 5, 1)).in_training_population  # member on 31 May
    assert _row(data, date(2021, 6, 1)).in_training_population
    assert not _row(_ticker(facts=[]), date(2021, 6, 1)).in_training_population


def test_rows_start_once_a_year_of_price_history_exists() -> None:
    rows = build_ticker_panel(
        TickerData("AAA", _bars(2018, 60), [], [], None), start=date(2000, 1, 1)
    )

    assert rows[0].as_of == date(2019, 1, 31)


def test_matrix_keeps_none_for_missing_values() -> None:
    rows = build_ticker_panel(
        _ticker(facts=_facts(2020, filed=date(2021, 2, 1), **_BASE)), start=date(2021, 6, 1)
    )
    matrix = build_feature_matrix(rows)

    assert matrix.feature_set_version == FEATURE_SET_VERSION
    assert matrix.columns == list(FEATURE_COLUMNS)
    assert matrix.as_of_dates[0] == date(2021, 6, 30)
    assert None in matrix.values[0]


def test_matrix_from_zero_rows_is_an_error() -> None:
    with pytest.raises(FeatureBuildError):
        build_feature_matrix([])


def test_a_split_between_two_filings_is_not_share_issuance() -> None:
    """FY2019 1,000 shares, a 4:1 split, FY2020 4,000 shares: no new shares were issued."""
    facts = _facts(2019, filed=date(2020, 2, 1), **{**_BASE, "wavg_shares": 1_000.0}) + _facts(
        2020, filed=date(2021, 2, 1), **{**_BASE, "wavg_shares": 4_000.0}
    )
    data = TickerData(
        ticker="AAA",
        bars=_bars(2018, 60, growth=0.0),
        splits=[SplitEvent(date(2020, 8, 31), 4.0)],
        facts=facts,
        sp500_added=None,
    )

    features = _row(data, date(2021, 3, 1)).features

    assert features["share_issuance"] == pytest.approx(0.0)
