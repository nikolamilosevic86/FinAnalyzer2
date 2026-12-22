"""Feature builder tests (P3.1, design §6.1) — point-in-time discipline.

The classic silent bug in ML-for-finance pipelines is look-ahead: a
feature row dated ``t`` that already contains information filed after
``t``. These tests pin the discipline:

- statement-derived features are lagged by ``filed_at`` (a feature at
  date t must not see data filed after t);
- the original 8 paper features are present (market cap and price
  log-transformed per §6.1 modernization);
- sector-relative z-scores match a hand-computed reference;
- Graham margin of safety is included as a feature (§6.1 extension);
- the feature matrix is versioned (``feature_set_version``) so every
  ``model_output`` row is reproducible.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from app.ml.features import (
    EXTENSION_FEATURES,
    FEATURE_SET_VERSION,
    PAPER_FEATURES,
    FeatureBuildError,
    build_feature_matrix,
    build_feature_row,
)
from app.scoring.pillars.graham import graham_intrinsic_value, margin_of_safety

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# A company whose FY2024 statements were filed 2025-02-15 — any feature
# dated before that must NOT see the FY2024 numbers.
_FILED_AT = datetime(2025, 2, 15, 6, 0, tzinfo=UTC)


def _statements(**overrides: Decimal) -> dict[str, dict[str, Decimal | None]]:
    """Statement payload in the EDGAR-sync shape (current + prior)."""
    base: dict[str, dict[str, Decimal | None]] = {
        "NetIncomeLoss": {"current": Decimal("1000"), "prior": Decimal("800")},
        "Assets": {"current": Decimal("20000"), "prior": Decimal("18000")},
        "Revenues": {"current": Decimal("50000"), "prior": Decimal("45000")},
        "GrossProfit": {"current": Decimal("15000"), "prior": Decimal("13000")},
        "StockholdersEquity": {"current": Decimal("9000"), "prior": Decimal("8500")},
        "EarningsPerShareDiluted": {"current": Decimal("5.0"), "prior": Decimal("4.0")},
    }
    for concept, value in overrides.items():
        base[concept] = {"current": value, "prior": None}
    return base


def _prices(
    end: date, days: int, *, start_value: float = 100.0, daily: float = 0.001
) -> list[tuple[date, Decimal]]:
    """A deterministic price series ending at ``end``."""
    series: list[tuple[date, Decimal]] = []
    value = start_value
    for i in range(days):
        series.append((end - timedelta(days=days - 1 - i), Decimal(str(round(value, 6)))))
        value *= 1 + daily
    return series


def _snapshot(**overrides: Decimal) -> dict[str, Decimal]:
    """A fundamentals snapshot payload (quote-level fields)."""
    base: dict[str, Decimal] = {
        "market_cap": Decimal("5_000_000_000"),
        "book_value": Decimal("90_000_000"),
        "dividend_yield": Decimal("0.015"),
        "pe_ratio": Decimal("20.0"),
        "pb_ratio": Decimal("2.5"),
        "ps_ratio": Decimal("1.2"),
        "shares_outstanding": Decimal("1_000_000_000"),
    }
    base.update(overrides)
    return base


def _sector_peers() -> list[dict[str, Decimal]]:
    """A small sector cross-section with a known P/E median of 20."""
    return [
        _snapshot(pe_ratio=Decimal("10.0")),
        _snapshot(pe_ratio=Decimal("20.0")),
        _snapshot(pe_ratio=Decimal("30.0")),
        _snapshot(pe_ratio=Decimal("40.0")),
        _snapshot(pe_ratio=Decimal("20.0")),
    ]


# ---------------------------------------------------------------------------
# Point-in-time discipline (the classic silent bug)
# ---------------------------------------------------------------------------


def test_features_point_in_time() -> None:
    """A feature row at date t must not see statements filed after t.

    EPS jumps from 4.0 (FY2023) to 5.0 (FY2024, filed 2025-02-15). A row
    dated 2025-01-01 must use the FY2023 EPS; a row dated 2025-03-01 sees
    the FY2024 EPS.
    """
    before = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 1, 1),
        price_history=_prices(date(2025, 1, 1), 400),
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    after = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=_prices(date(2025, 3, 1), 400),
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    assert before["eps_ttm"] == pytest.approx(4.0)
    assert after["eps_ttm"] == pytest.approx(5.0)


def test_features_without_filed_at_use_period_end_lag() -> None:
    """Statements without ``filed_at`` fall back to period_end + a lag.

    The design's point-in-time rule needs *some* conservative filing
    delay; without EDGAR metadata the builder assumes statements become
    known 90 days after period_end (a documented conservative default).
    """
    period_end = date(2024, 12, 31)
    conservative_known = period_end + timedelta(days=90)
    before = build_feature_row(
        ticker="TEST",
        as_of=conservative_known - timedelta(days=1),
        price_history=_prices(conservative_known - timedelta(days=1), 400),
        statements=_statements(),
        statement_period_end=period_end,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    after = build_feature_row(
        ticker="TEST",
        as_of=conservative_known + timedelta(days=1),
        price_history=_prices(conservative_known + timedelta(days=1), 400),
        statements=_statements(),
        statement_period_end=period_end,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    assert before["eps_ttm"] == pytest.approx(4.0)
    assert after["eps_ttm"] == pytest.approx(5.0)


def test_features_missing_statements_yield_none_not_zero() -> None:
    """No statements available → statement features are None, never 0.

    A zero would silently look like "no earnings" to the model; a missing
    value is honest and handled by the model's NaN path.
    """
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=_prices(date(2025, 3, 1), 400),
        statements=None,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    assert row["eps_ttm"] is None
    assert row["roe"] is None


# ---------------------------------------------------------------------------
# The original 8 paper features (§6.1)
# ---------------------------------------------------------------------------


def test_original_8_features_present_and_log_transformed() -> None:
    """All 8 paper features exist; market cap and price are log-transformed.

    §6.1 modernization: raw level features (price, market cap, book value)
    are non-stationary and sector-biased, so the two level features are
    log-transformed while the paper's method remains identifiable.
    """
    assert set(PAPER_FEATURES) == {
        "market_cap_log",
        "book_value",
        "dividend_yield",
        "eps_ttm",
        "pe_ratio",
        "pb_ratio",
        "ps_ratio",
        "price_log",
    }
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=_prices(date(2025, 3, 1), 400),
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    assert row["market_cap_log"] == pytest.approx(math.log(5_000_000_000))
    assert row["price_log"] == pytest.approx(math.log(float(_prices(date(2025, 3, 1), 400)[-1][1])))
    assert row["book_value"] == pytest.approx(90_000_000)
    assert row["dividend_yield"] == pytest.approx(0.015)
    assert row["pe_ratio"] == pytest.approx(20.0)


def test_extension_features_declared() -> None:
    """The extension set covers §6.1's documented groups."""
    for feature in (
        "pe_z",
        "pb_z",
        "ps_z",
        "ev_ebitda_z",
        "peg_z",
        "graham_mos",
        "roe",
        "roa",
        "gross_margin",
        "fcf_margin",
        "revenue_growth",
        "eps_growth",
        "momentum_6m",
        "momentum_12m",
        "dist_from_52w_high",
        "vol_1y",
        "altman_z",
    ):
        assert feature in EXTENSION_FEATURES, f"missing extension feature {feature}"


# ---------------------------------------------------------------------------
# Sector-relative z-scores
# ---------------------------------------------------------------------------


def test_sector_relative_zscores_match_reference() -> None:
    """P/E z-score vs the sector cross-section matches the hand value.

    Cross-section [10, 20, 30, 40, 20]: mean 24, population sd
    sqrt((196+16+36+256+16)/5) = sqrt(104) ≈ 10.198. Target 20 →
    z = (20 − 24)/10.198 ≈ −0.3922.
    """
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=_prices(date(2025, 3, 1), 400),
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    expected = (20.0 - 24.0) / math.sqrt(104.0)
    assert row["pe_z"] == pytest.approx(expected, rel=1e-6)


def test_zscore_missing_cross_section_is_none() -> None:
    """No peers → the z-score is None, not 0 (no fabricated signal)."""
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=_prices(date(2025, 3, 1), 400),
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=[],
    )
    assert row["pe_z"] is None


# ---------------------------------------------------------------------------
# Graham MoS as a feature (§6.1 extension)
# ---------------------------------------------------------------------------


def test_graham_mos_included_as_feature() -> None:
    """The Graham margin of safety lands in the feature row.

    V = 5.0 × (8.5 + 2·10) × 4.4 / 4.4 = 142.5; price 100 →
    MoS = (142.5 − 100)/142.5 ≈ 0.2982.
    """
    price = float(_prices(date(2025, 3, 1), 400)[-1][1])
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=_prices(date(2025, 3, 1), 400),
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
        graham_growth_g=10.0,
        graham_bond_yield_y=4.4,
    )
    v = graham_intrinsic_value(eps=5.0, growth_g=10.0, bond_yield_y=4.4)
    expected = margin_of_safety(intrinsic_v=v, price=price)
    assert row["graham_mos"] == pytest.approx(expected, rel=1e-6)


def test_graham_mos_none_when_price_missing() -> None:
    """No price history → MoS is None (no fabricated anchor)."""
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=[],
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
        graham_growth_g=10.0,
        graham_bond_yield_y=4.4,
    )
    assert row["graham_mos"] is None


# ---------------------------------------------------------------------------
# Momentum / risk features from price history
# ---------------------------------------------------------------------------


def test_momentum_and_risk_features_computed() -> None:
    """6m/12m momentum, 52w-high distance, and 1y vol come from prices."""
    history = _prices(date(2025, 3, 1), 400, daily=0.001)
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=history,
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    assert row["momentum_6m"] is not None and row["momentum_6m"] > 0
    assert row["momentum_12m"] is not None and row["momentum_12m"] > row["momentum_6m"]
    assert row["dist_from_52w_high"] == pytest.approx(0.0, abs=1e-9)  # at the high
    assert row["vol_1y"] is not None and row["vol_1y"] > 0


def test_short_price_history_degrades_to_none() -> None:
    """A 30-day history cannot produce 12m momentum — None, not garbage."""
    row = build_feature_row(
        ticker="TEST",
        as_of=date(2025, 3, 1),
        price_history=_prices(date(2025, 3, 1), 30),
        statements=_statements(),
        statement_filed_at=_FILED_AT,
        snapshot=_snapshot(),
        sector_peers=_sector_peers(),
    )
    assert row["momentum_12m"] is None
    assert row["momentum_6m"] is None


# ---------------------------------------------------------------------------
# Versioned matrix
# ---------------------------------------------------------------------------


def test_feature_matrix_versioned() -> None:
    """The matrix carries its ``feature_set_version`` and column order."""
    rows = [
        build_feature_row(
            ticker="AAA",
            as_of=date(2025, 3, 1),
            price_history=_prices(date(2025, 3, 1), 400),
            statements=_statements(),
            statement_filed_at=_FILED_AT,
            snapshot=_snapshot(),
            sector_peers=_sector_peers(),
        ),
        build_feature_row(
            ticker="BBB",
            as_of=date(2025, 3, 1),
            price_history=_prices(date(2025, 3, 1), 400, start_value=50.0),
            statements=_statements(),
            statement_filed_at=_FILED_AT,
            snapshot=_snapshot(),
            sector_peers=_sector_peers(),
        ),
    ]
    matrix = build_feature_matrix(rows)
    assert matrix.feature_set_version == FEATURE_SET_VERSION
    assert matrix.tickers == ["AAA", "BBB"]
    # Column order is stable: paper features first, then extensions.
    assert matrix.columns[: len(PAPER_FEATURES)] == list(PAPER_FEATURES)
    assert matrix.columns[len(PAPER_FEATURES) :] == list(EXTENSION_FEATURES)
    assert len(matrix.values) == 2
    assert all(len(row) == len(matrix.columns) for row in matrix.values)


def test_feature_matrix_reproducible_from_same_inputs() -> None:
    """Same inputs → byte-identical matrix (reproducibility contract)."""
    kwargs = {
        "as_of": date(2025, 3, 1),
        "price_history": _prices(date(2025, 3, 1), 400),
        "statements": _statements(),
        "statement_filed_at": _FILED_AT,
        "snapshot": _snapshot(),
        "sector_peers": _sector_peers(),
        "graham_growth_g": 10.0,
        "graham_bond_yield_y": 4.4,
    }
    first = build_feature_matrix([build_feature_row(ticker="AAA", **kwargs)])
    second = build_feature_matrix([build_feature_row(ticker="AAA", **kwargs)])
    assert first.values == second.values
    assert first.columns == second.columns


def test_empty_rows_raise_typed_error() -> None:
    """An empty row list is a caller bug — typed error, not silent matrix."""
    with pytest.raises(FeatureBuildError):
        build_feature_matrix([])
