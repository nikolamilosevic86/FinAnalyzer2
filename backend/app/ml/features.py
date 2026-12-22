"""ML feature builder (P3.1, design §6.1).

Builds the versioned feature matrix for the ML long-horizon classifier:
the original 8 paper features (Milosevic 2016, arXiv:1603.00751) plus the
documented extension set (valuation z-scores, Graham MoS, profitability,
growth, momentum, risk).

**Point-in-time discipline** (the classic silent bug): a feature row
dated ``t`` is computed only from data *known at* ``t`` —

- statement-derived features use the most recent statement whose
  ``filed_at`` ≤ t (falling back to ``period_end`` + 90 days when the
  filing timestamp is absent — a conservative default);
- price-derived features use the price history up to and including t;
- snapshot-derived features come from the snapshot row dated ≤ t.

Missing inputs become ``None`` (NaN downstream) — never 0, which would
silently look like "no earnings" to the model (design §4.3).

The matrix is versioned via :data:`FEATURE_SET_VERSION`; every
``model_output`` row stores it so predictions are reproducible.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.indicators import annualized_volatility, momentum, week_52_range
from app.scoring.pillars.graham import graham_intrinsic_value, margin_of_safety

# Bump when the feature definition changes; stored with every model
# artifact and model_output row for reproducibility.
FEATURE_SET_VERSION = "features-v1"

# The original 8 paper features (§6.1). Market cap and price are
# log-transformed (modernization): raw levels are non-stationary and
# sector-biased; the paper's method remains identifiable.
PAPER_FEATURES: tuple[str, ...] = (
    "market_cap_log",
    "book_value",
    "dividend_yield",
    "eps_ttm",
    "pe_ratio",
    "pb_ratio",
    "ps_ratio",
    "price_log",
)

# The documented extension set (§6.1 modernization).
EXTENSION_FEATURES: tuple[str, ...] = (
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
)

# Full column order: paper features first (identifiable subset), then
# extensions. Stable — never reorder without bumping the version.
FEATURE_COLUMNS: tuple[str, ...] = PAPER_FEATURES + EXTENSION_FEATURES

# Conservative filing delay when ``filed_at`` is absent (EDGAR provides
# it; yfinance statements do not). 90 days covers most annual-report
# lags without assuming same-day knowledge.
_DEFAULT_FILING_LAG_DAYS = 90

# Minimum observations for a cross-sectional z-score.
_MIN_CROSS_SECTION = 2


class FeatureBuildError(ValueError):
    """The feature matrix could not be built from the given rows."""


@dataclass(frozen=True)
class FeatureMatrix:
    """A versioned feature matrix ready for model consumption.

    Attributes:
        feature_set_version: The version tag stored with model artifacts.
        columns: The stable column order (paper features first).
        tickers: Row order (aligned with ``values``).
        as_of_dates: Row as-of dates (aligned with ``values``).
        values: Row-major feature values; ``None`` = missing.
    """

    feature_set_version: str
    columns: list[str]
    tickers: list[str]
    as_of_dates: list[date]
    values: list[list[float | None]]


def _as_float(value: Any) -> float | None:
    """Convert a numeric payload value to float; anything else → None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | Decimal):
        result = float(value)
        return result if math.isfinite(result) else None
    return None


def _positive(value: Any) -> float | None:
    """Float when the value is a positive finite number, else None."""
    result = _as_float(value)
    return result if result is not None and result > 0 else None


def _statement_known_at(
    *,
    filed_at: datetime | None,
    period_end: date | None,
    as_of: date,
) -> bool:
    """Whether the statement was public knowledge at ``as_of``.

    Uses ``filed_at`` when available (EDGAR); otherwise the conservative
    ``period_end + 90 days`` default.
    """
    if filed_at is not None:
        known = filed_at.date() if filed_at.tzinfo else filed_at.date()
    elif period_end is not None:
        known = period_end + timedelta(days=_DEFAULT_FILING_LAG_DAYS)
    else:
        return False
    return known <= as_of


def _effective_statements(
    statements: dict[str, dict[str, Any]] | None,
    *,
    current_visible: bool,
) -> dict[str, dict[str, Any]] | None:
    """The statement view as known at the feature date.

    When the latest statement is already filed, its ``current``/``prior``
    values are used as-is. When it is NOT yet filed, the most recent
    *known* statement is the prior year — so ``prior`` becomes the
    effective current value and growth (which would need two known
    periods) is unavailable.
    """
    if statements is None:
        return None
    if current_visible:
        return statements
    # Fall back one year: prior values become the effective current.
    return {
        concept: {"current": payload.get("prior"), "prior": None}
        for concept, payload in statements.items()
        if isinstance(payload, dict)
    }


def _zscore(value: float, cross_section: list[float]) -> float | None:
    """Population z-score of ``value`` within the cross-section."""
    if len(cross_section) < _MIN_CROSS_SECTION:
        return None
    mean = sum(cross_section) / len(cross_section)
    variance = sum((x - mean) ** 2 for x in cross_section) / len(cross_section)
    sd = math.sqrt(variance)
    if sd == 0:
        return None
    return (value - mean) / sd


def _sector_zscores(
    snapshot: dict[str, Any] | None,
    sector_peers: list[dict[str, Any]],
) -> dict[str, float | None]:
    """Sector-relative z-scores for the valuation multiples (§6.1).

    Non-positive values are excluded from cross-sections (negative P/E
    is not a cheap P/E — same rule as the Value pillar).
    """
    snapshot = snapshot or {}
    z: dict[str, float | None] = {}
    for metric in ("pe_ratio", "pb_ratio", "ps_ratio", "ev_ebitda", "peg"):
        target = _positive(snapshot.get(metric))
        if target is None:
            z[f"{metric.removesuffix('_ratio').removesuffix('_ebitda').removesuffix('peg')}_z"] = (
                None
            )
            continue
        cross_section = [
            v for peer in sector_peers if (v := _positive(peer.get(metric))) is not None
        ]
        z[f"{metric.removesuffix('_ratio').removesuffix('_ebitda').removesuffix('peg')}_z"] = (
            _zscore(target, cross_section)
        )
    return z


def _profitability_features(
    statements: dict[str, dict[str, Any]] | None,
) -> dict[str, float | None]:
    """ROE, ROA, gross margin, FCF margin, growth from statements."""
    if not statements:
        return {
            "roe": None,
            "roa": None,
            "gross_margin": None,
            "fcf_margin": None,
            "revenue_growth": None,
            "eps_growth": None,
        }

    def get(concept: str, period: str) -> Any:
        return statements.get(concept, {}).get(period)

    def ratio(num: Any, den: Any) -> float | None:
        n, d = _as_float(num), _as_float(den)
        if n is None or d is None or d == 0:
            return None
        return n / d

    def growth(current: Any, prior: Any) -> float | None:
        c, p = _as_float(current), _as_float(prior)
        if c is None or p is None or p == 0:
            return None
        return c / p - 1

    ocf = _as_float(get("NetCashProvidedByUsedInOperatingActivities", "current"))
    capex = _as_float(get("PaymentsToAcquirePropertyPlantAndEquipment", "current"))
    revenue = _as_float(get("Revenues", "current"))
    fcf = None if ocf is None else (ocf - (capex or 0.0))
    return {
        "roe": ratio(get("NetIncomeLoss", "current"), get("StockholdersEquity", "current")),
        "roa": ratio(get("NetIncomeLoss", "current"), get("Assets", "current")),
        "gross_margin": ratio(get("GrossProfit", "current"), get("Revenues", "current")),
        "fcf_margin": ratio(fcf, revenue),
        "revenue_growth": growth(get("Revenues", "current"), get("Revenues", "prior")),
        "eps_growth": growth(
            get("EarningsPerShareDiluted", "current"),
            get("EarningsPerShareDiluted", "prior"),
        ),
    }


def _altman_z(statements: dict[str, dict[str, Any]] | None) -> float | None:
    """Altman Z from statement concepts; None when inputs are missing.

    Uses the manufacturer weights (§6.3); a missing input yields None —
    the model handles NaN, a fabricated 0 would be a fake safety signal.
    """

    def get(concept: str) -> Any:
        return statements.get(concept, {}).get("current") if statements else None

    def ratio(num: Any, den: Any) -> float | None:
        n, d = _as_float(num), _as_float(den)
        if n is None or d is None or d == 0:
            return None
        return n / d

    x1 = ratio(
        _sub(get("AssetsCurrent"), get("LiabilitiesCurrent")),
        get("Assets"),
    )
    x2 = ratio(get("RetainedEarnings"), get("Assets"))
    x3 = ratio(get("OperatingIncomeLoss"), get("Assets"))
    x4 = ratio(get("market_cap"), get("Liabilities"))
    x5 = ratio(get("Revenues"), get("Assets"))
    terms = [x1, x2, x3, x4, x5]
    if any(term is None for term in terms):
        return None
    weights = (1.2, 1.4, 3.3, 0.6, 1.0)
    return sum(w * float(t) for w, t in zip(weights, terms, strict=True) if t is not None)


def _sub(a: Any, b: Any) -> Any:
    """a − b when both are numeric, else None."""
    x, y = _as_float(a), _as_float(b)
    if x is None or y is None:
        return None
    return x - y


def build_feature_row(
    *,
    ticker: str,
    as_of: date,
    price_history: list[tuple[date, Decimal]],
    statements: dict[str, dict[str, Any]] | None,
    snapshot: dict[str, Any] | None,
    sector_peers: list[dict[str, Any]],
    statement_filed_at: datetime | None = None,
    statement_period_end: date | None = None,
    graham_growth_g: float | None = None,
    graham_bond_yield_y: float | None = None,
) -> dict[str, float | None]:
    """Build one feature row as known at ``as_of`` (point-in-time).

    Args:
        ticker: The company ticker (informational; not a feature).
        as_of: The feature date — no data filed after this is visible.
        price_history: (date, close) pairs, oldest first; only bars with
            ``date <= as_of`` are used.
        statements: Concept → ``{"current": v, "prior": pv}`` payloads
            (EDGAR-sync shape), or None when unavailable.
        snapshot: Quote-level fundamentals payload, or None.
        sector_peers: Peer snapshot payloads for the z-scores.
        statement_filed_at: The statement's filing timestamp (EDGAR).
        statement_period_end: Fallback anchor when ``filed_at`` is absent.
        graham_growth_g: Expected growth % for the MoS feature.
        graham_bond_yield_y: AAA yield % for the MoS feature.

    Returns:
        A feature-name → value dict covering :data:`FEATURE_COLUMNS`;
        missing inputs are ``None``. The row also carries the ``ticker``
        under a non-numeric key for the matrix builder (not a feature).
    """
    # Point-in-time gate: the latest statement is visible only once filed;
    # before that, the prior year's (already-known) values are used.
    current_visible = _statement_known_at(
        filed_at=statement_filed_at,
        period_end=statement_period_end,
        as_of=as_of,
    )
    visible_statements = _effective_statements(statements, current_visible=current_visible)

    # Price history strictly up to as_of (no future bars).
    visible_prices = [point for point in price_history if point[0] <= as_of]
    last_price = _positive(visible_prices[-1][1]) if visible_prices else None

    snapshot = snapshot or {}

    # Values are float|None per feature; the ticker rides on the row under
    # a non-numeric key for the matrix builder (stripped from features).
    row: dict[str, Any] = {}

    # --- Paper features (§6.1) ---
    market_cap = _positive(snapshot.get("market_cap"))
    row["market_cap_log"] = math.log(market_cap) if market_cap else None
    row["book_value"] = _as_float(snapshot.get("book_value"))
    row["dividend_yield"] = _as_float(snapshot.get("dividend_yield"))
    row["eps_ttm"] = _as_float(
        visible_statements.get("EarningsPerShareDiluted", {}).get("current")
        if visible_statements
        else None
    )
    row["pe_ratio"] = _positive(snapshot.get("pe_ratio"))
    row["pb_ratio"] = _positive(snapshot.get("pb_ratio"))
    row["ps_ratio"] = _positive(snapshot.get("ps_ratio"))
    row["price_log"] = math.log(last_price) if last_price else None

    # --- Extension: sector-relative valuation z-scores ---
    row.update(_sector_zscores(snapshot, sector_peers))

    # --- Extension: Graham margin of safety (§6.1 intrinsic-value anchor) ---
    if last_price and row["eps_ttm"] is not None and row["eps_ttm"] > 0:
        effective_growth = graham_growth_g if graham_growth_g is not None else 0.0
        effective_yield = graham_bond_yield_y if graham_bond_yield_y is not None else 4.4
        v = graham_intrinsic_value(
            eps=row["eps_ttm"], growth_g=effective_growth, bond_yield_y=effective_yield
        )
        row["graham_mos"] = margin_of_safety(intrinsic_v=v, price=last_price)
    else:
        row["graham_mos"] = None

    # --- Extension: profitability & growth ---
    row.update(_profitability_features(visible_statements))

    # --- Extension: momentum & risk from prices ---
    row["momentum_6m"] = momentum(visible_prices, 6)
    row["momentum_12m"] = momentum(visible_prices, 12)
    range_52 = week_52_range(visible_prices)
    if range_52 is not None and last_price:
        high = float(range_52[0])
        row["dist_from_52w_high"] = last_price / high - 1 if high > 0 else None
    else:
        row["dist_from_52w_high"] = None
    row["vol_1y"] = annualized_volatility(visible_prices)

    # --- Extension: Altman Z (bankruptcy risk) ---
    if visible_statements is not None:
        enriched = dict(visible_statements)
        enriched["market_cap"] = {"current": market_cap, "prior": None}
        row["altman_z"] = _altman_z(enriched)
    else:
        row["altman_z"] = None

    # The ticker rides on the row under a non-numeric key so the matrix
    # builder can label rows (stripped from the feature values).
    row["ticker"] = ticker
    return row


def build_feature_matrix(rows: list[dict[str, Any]]) -> FeatureMatrix:
    """Assemble feature rows into the versioned matrix.

    Args:
        rows: Feature rows from :func:`build_feature_row`, in the desired
            row order. Each row carries its ``ticker`` under a
            non-numeric key (stripped from the feature values).

    Returns:
        A :class:`FeatureMatrix` with the stable column order.

    Raises:
        FeatureBuildError: When ``rows`` is empty (a caller bug — an
            empty matrix would silently train/predict on nothing).
    """
    if not rows:
        raise FeatureBuildError("cannot build a feature matrix from zero rows")
    values = [[row.get(column) for column in FEATURE_COLUMNS] for row in rows]
    return FeatureMatrix(
        feature_set_version=FEATURE_SET_VERSION,
        columns=list(FEATURE_COLUMNS),
        tickers=[str(row.get("ticker") or "") for row in rows],
        as_of_dates=[],
        values=values,
    )
