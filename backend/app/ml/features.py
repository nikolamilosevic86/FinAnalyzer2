"""ML feature builder, features-v2 (design §6.1): clean point-in-time monthly panels.

One row per ticker per month-end. The original 8 features of Milosevic (2016,
arXiv:1603.00751) come first, followed by a documented extension set (value,
quality, growth, investment, momentum and risk factors from the asset-pricing
literature).

**Point-in-time discipline.** A row dated ``t`` uses only what the market knew at
``t``:

- *Facts* are first-reported annual values (:class:`Fact`). A fact is visible once
  its first 10-K was filed (``filed_on`` ≤ t). Later restatements never reach older
  rows. A fiscal year that ended more than :data:`MAX_FACT_AGE_DAYS` before ``t`` is
  stale and ignored.
- *Prices* are monthly bars up to and including ``t``. Stored closes are
  split-adjusted to today's share basis, so the price, EPS and book value per share
  are moved back to the share basis of ``t`` with the split events after ``t``.
  Without this step a future split would leak into old rows: a stock that later
  splits looks "cheap per share" years earlier.
- *Share counts* are as reported (cover-page count, else weighted-average diluted
  shares) and moved forward to ``t``'s basis with the splits between their filing
  date and ``t``.
- *Index membership* is point-in-time. :attr:`PanelRow.in_training_population` is
  true only when the company was already an S&P 500 member at ``t``, so the training
  set does not know which companies will join the index later (survivorship bias).

Missing inputs stay ``None`` (NaN for the model), never 0. A 0 would look like
"no earnings" (design §4.3). The tree model learns how to route missing values.

The matrix is versioned via :data:`FEATURE_SET_VERSION`. Every ``model_output`` row
stores it, so predictions are reproducible.
"""

from __future__ import annotations

import calendar
import math
from dataclasses import dataclass, field
from datetime import date

# Bump when the feature definition changes (stored with every model artifact/output).
FEATURE_SET_VERSION = "features-v2"

# The original 8 paper features. Market cap and price are log-transformed:
# raw levels are heavy-tailed, and the trees only need their order.
PAPER_FEATURES: tuple[str, ...] = (
    "market_cap_log",
    "book_value_per_share",
    "dividend_yield",
    "eps",
    "pe_ratio",
    "pb_ratio",
    "ps_ratio",
    "price_log",
)

# Extension set (design §6.1 modernisation); see docs/ml-pipeline.md for definitions.
EXTENSION_FEATURES: tuple[str, ...] = (
    "earnings_yield",
    "book_to_market",
    "sales_yield",
    "cf_yield",
    "fcf_yield",
    "roe",
    "roa",
    "gross_margin",
    "op_margin",
    "gp_assets",
    "accruals",
    "leverage",
    "current_ratio",
    "altman_z",
    "rev_growth",
    "ni_growth",
    "asset_growth",
    "share_issuance",
    "roa_change",
    "rnd_sales",
    "mom_12_1",
    "mom_6",
    "mom_1",
    "ret_36_12",
    "vol_12",
    "dist_52w_high",
)

# Stable column order: paper features first. Never reorder without a version bump.
FEATURE_COLUMNS: tuple[str, ...] = PAPER_FEATURES + EXTENSION_FEATURES

# A fiscal year older than this (days from its end to the row date) is stale:
# ~1 year plus the longest normal 10-K filing lag.
MAX_FACT_AGE_DAYS = 550
# A cover-page share count older than this (days) is not used.
MAX_SHARE_COUNT_AGE_DAYS = 500
# Prior fiscal year for growth rates: its end lies this many days before the current one.
_PRIOR_YEAR_MIN_DAYS = 330
_PRIOR_YEAR_MAX_DAYS = 400
# Months of history a row needs (momentum, 1-year volatility, 52-week high).
_LOOKBACK_MONTHS = 12
_LONG_LOOKBACK_MONTHS = 36
# Label horizon: one year of monthly bars.
FORWARD_MONTHS = 12
_MONTHS_PER_YEAR = 12
_COVER_SHARES = "cover_shares"
# Altman (1968) Z-score weights.
_ALTMAN_WEIGHTS = (1.2, 1.4, 3.3, 0.6, 1.0)


class FeatureBuildError(ValueError):
    """The feature matrix could not be built from the given rows."""


@dataclass(frozen=True)
class MonthlyBar:
    """One calendar month of prices (today's split basis, listing currency).

    Attributes:
        month: First day of the month.
        close: Last close of the month, split-adjusted to today's basis.
        adj_close: Split- and dividend-adjusted close (total-return series).
        high: Highest price of the month (today's basis), or None.
        dividend: Cash per share paid in the month (today's basis); None = unknown.
    """

    month: date
    close: float
    adj_close: float
    high: float | None
    dividend: float | None


@dataclass(frozen=True)
class SplitEvent:
    """A split on ``date``: ``ratio`` new shares per old share (4.0 = 4-for-1)."""

    date: date
    ratio: float


@dataclass(frozen=True)
class Fact:
    """A first-reported annual fact.

    Attributes:
        concept: Short field name (``revenue``, ``net_income``, ``cover_shares`` …).
        period_end: Fiscal period end (count date for ``cover_shares``).
        value: As reported (currency units; shares on the filing date's basis).
        filed_on: Date of the first filing that carried the value.
    """

    concept: str
    period_end: date
    value: float
    filed_on: date


@dataclass(frozen=True)
class TickerData:
    """Everything the panel builder needs for one ticker.

    Attributes:
        ticker: The company ticker.
        bars: Monthly bars (any order; one per month).
        splits: Split events (any order).
        facts: First-reported annual facts.
        sp500_added: S&P 500 entry date (None = not a member).
        clean_history: True when ``facts`` are first-reported with original filing
            dates. Rows built from restated fallback data are scored but never
            trained on.
    """

    ticker: str
    bars: list[MonthlyBar]
    splits: list[SplitEvent]
    facts: list[Fact]
    sp500_added: date | None
    clean_history: bool = True


@dataclass(frozen=True)
class PanelRow:
    """One point-in-time feature row.

    Attributes:
        ticker: The company ticker.
        as_of: Month-end the row is dated (today for the running month).
        features: Feature name → value (``None`` = missing).
        forward_return: Total return over the next 12 months (decimal fraction),
            or None when that window is incomplete.
        in_training_population: Whether the row may be used for training
            (point-in-time S&P 500 member with clean, first-reported history).
    """

    ticker: str
    as_of: date
    features: dict[str, float | None]
    forward_return: float | None
    in_training_population: bool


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
    values: list[list[float | None]] = field(default_factory=list)


def _month_index(day: date) -> int:
    return day.year * _MONTHS_PER_YEAR + day.month - 1


def _month_end(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    """``numerator / denominator`` when both are known and the denominator is non-zero."""
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def _positive_ratio(numerator: float | None, denominator: float | None) -> float | None:
    """A ratio whose denominator must be positive (multiples of losses are meaningless)."""
    return _ratio(numerator, denominator) if denominator is not None and denominator > 0 else None


def _growth(current: float | None, prior: float | None) -> float | None:
    """Year-over-year growth (decimal fraction); needs a positive prior value."""
    if current is None or prior is None or prior <= 0:
        return None
    return current / prior - 1


class _FactBook:
    """First-reported facts of one ticker, queried as known at a date."""

    def __init__(self, facts: list[Fact]) -> None:
        self._by_concept: dict[str, list[Fact]] = {}
        for fact in sorted(facts, key=lambda f: f.period_end):
            if math.isfinite(fact.value):
                self._by_concept.setdefault(fact.concept, []).append(fact)

    def latest(
        self, concept: str, as_of: date, max_age_days: int = MAX_FACT_AGE_DAYS
    ) -> Fact | None:
        """The newest fresh fact of ``concept`` already filed at ``as_of``."""
        for fact in reversed(self._by_concept.get(concept, [])):
            if fact.filed_on <= as_of and fact.period_end <= as_of:
                return fact if (as_of - fact.period_end).days <= max_age_days else None
        return None

    def prior(self, concept: str, current: Fact, as_of: date) -> Fact | None:
        """The previous fiscal year's fact of ``concept``, if filed by ``as_of``."""
        for fact in self._by_concept.get(concept, []):
            gap = (current.period_end - fact.period_end).days
            if _PRIOR_YEAR_MIN_DAYS <= gap <= _PRIOR_YEAR_MAX_DAYS and fact.filed_on <= as_of:
                return fact
        return None


def _split_factor(splits: list[SplitEvent], after: date, until: date | None = None) -> float:
    """Product of split ratios with ``after < date`` (and ``date ≤ until`` when given)."""
    factor = 1.0
    for split in splits:
        if split.date > after and (until is None or split.date <= until):
            factor *= split.ratio
    return factor


def _shares_at(book: _FactBook, splits: list[SplitEvent], as_of: date) -> float | None:
    """Shares outstanding on ``as_of``'s basis: cover-page count, else weighted average.

    A cover-page count is on the basis of its count date; a 10-K's weighted average is
    restated to the basis of its filing date (splits before issuance are retroactive).
    """
    cover = book.latest(_COVER_SHARES, as_of, MAX_SHARE_COUNT_AGE_DAYS)
    if cover is not None and cover.value > 0:
        return cover.value * _split_factor(splits, cover.period_end, as_of)
    average = book.latest("wavg_shares", as_of)
    if average is None or average.value <= 0:
        return None
    return average.value * _split_factor(splits, average.filed_on, as_of)


def _price_features(
    bars: dict[int, MonthlyBar], index: int, raw_price: float
) -> dict[str, float | None]:
    """Momentum, risk and dividend features from monthly bars (today's basis)."""

    def adj(offset: int) -> float | None:
        bar = bars.get(index - offset)
        return bar.adj_close if bar is not None and bar.adj_close > 0 else None

    def total_return(newer: int, older: int) -> float | None:
        new, old = adj(newer), adj(older)
        return None if new is None or old is None else new / old - 1

    current = bars[index]
    window = [bars.get(index - k) for k in range(_LOOKBACK_MONTHS)]
    closes = [adj(k) for k in range(_LOOKBACK_MONTHS + 1)]
    vol: float | None = None
    if all(c is not None for c in closes):
        series = [c for c in reversed(closes) if c is not None]
        logs = [math.log(b / a) for a, b in zip(series, series[1:], strict=False)]
        mean = sum(logs) / len(logs)
        vol = math.sqrt(sum((x - mean) ** 2 for x in logs) / len(logs) * _MONTHS_PER_YEAR)
    highs = [b.high for b in window if b is not None and b.high is not None and b.high > 0]
    dividends = [b.dividend if b is not None else None for b in window]
    dividend_total = None if any(d is None for d in dividends) else sum(d for d in dividends if d)
    return {
        "price_log": math.log(raw_price),
        "mom_12_1": total_return(1, _LOOKBACK_MONTHS),
        "mom_6": total_return(0, 6),
        "mom_1": total_return(0, 1),
        "ret_36_12": total_return(_LOOKBACK_MONTHS, _LONG_LOOKBACK_MONTHS),
        "vol_12": vol,
        "dist_52w_high": current.close / max(highs) - 1 if highs else None,
        "dividend_yield": _ratio(dividend_total, current.close),
    }


def _fundamental_features(
    book: _FactBook, splits: list[SplitEvent], as_of: date, raw_price: float
) -> dict[str, float | None]:
    """Valuation, quality, growth and investment features known at ``as_of``."""
    latest = {
        concept: book.latest(concept, as_of)
        for concept in (
            "revenue",
            "net_income",
            "gross_profit",
            "cost_of_revenue",
            "operating_income",
            "rnd",
            "ocf",
            "capex",
            "assets",
            "liabilities",
            "equity",
            "assets_current",
            "liabilities_current",
            "retained_earnings",
            "wavg_shares",
        )
    }
    v = {concept: (fact.value if fact else None) for concept, fact in latest.items()}

    def prior(concept: str) -> float | None:
        fact = latest[concept]
        previous = None if fact is None else book.prior(concept, fact, as_of)
        return None if previous is None else previous.value

    def prior_shares() -> float | None:
        """Last year's share count on this year's filing basis (splits in between applied)."""
        fact = latest["wavg_shares"]
        previous = None if fact is None else book.prior("wavg_shares", fact, as_of)
        if fact is None or previous is None:
            return None
        return previous.value * _split_factor(splits, previous.filed_on, fact.filed_on)

    shares = _shares_at(book, splits, as_of)
    market_cap = raw_price * shares if shares is not None else None
    gross_profit = v["gross_profit"]
    if gross_profit is None and v["revenue"] is not None and v["cost_of_revenue"] is not None:
        gross_profit = v["revenue"] - v["cost_of_revenue"]
    prior_ni, prior_assets = prior("net_income"), prior("assets")
    prior_roa = _ratio(prior_ni, prior_assets)
    roa = _ratio(v["net_income"], v["assets"])
    free_cash_flow = (
        v["ocf"] - v["capex"] if v["ocf"] is not None and v["capex"] is not None else None
    )
    accruals = (
        _ratio(v["net_income"] - v["ocf"], v["assets"])
        if v["net_income"] is not None and v["ocf"] is not None
        else None
    )
    return {
        "market_cap_log": math.log(market_cap) if market_cap else None,
        "book_value_per_share": _ratio(v["equity"], shares),
        "eps": _ratio(v["net_income"], shares),
        "pe_ratio": _positive_ratio(market_cap, v["net_income"]),
        "pb_ratio": _positive_ratio(market_cap, v["equity"]),
        "ps_ratio": _positive_ratio(market_cap, v["revenue"]),
        "earnings_yield": _ratio(v["net_income"], market_cap),
        "book_to_market": _ratio(v["equity"], market_cap),
        "sales_yield": _ratio(v["revenue"], market_cap),
        "cf_yield": _ratio(v["ocf"], market_cap),
        "fcf_yield": _ratio(free_cash_flow, market_cap),
        "roe": _positive_ratio(v["net_income"], v["equity"]),
        "roa": roa,
        "gross_margin": _ratio(gross_profit, v["revenue"]),
        "op_margin": _ratio(v["operating_income"], v["revenue"]),
        "gp_assets": _ratio(gross_profit, v["assets"]),
        "accruals": accruals,
        "leverage": _ratio(v["liabilities"], v["assets"]),
        "current_ratio": _ratio(v["assets_current"], v["liabilities_current"]),
        "altman_z": _altman_z(v, market_cap),
        "rev_growth": _growth(v["revenue"], prior("revenue")),
        "ni_growth": _growth(v["net_income"], prior_ni),
        "asset_growth": _growth(v["assets"], prior_assets),
        "share_issuance": _growth(v["wavg_shares"], prior_shares()),
        "roa_change": roa - prior_roa if roa is not None and prior_roa is not None else None,
        "rnd_sales": _ratio(v["rnd"], v["revenue"]),
    }


def _altman_z(v: dict[str, float | None], market_cap: float | None) -> float | None:
    """Altman (1968) Z-score from the facts known at the row date (None if any input is missing)."""
    names = (
        "assets",
        "liabilities",
        "assets_current",
        "liabilities_current",
        "retained_earnings",
        "operating_income",
        "revenue",
    )
    if market_cap is None or any(v[n] is None for n in names):
        return None
    assets, liabilities = v["assets"], v["liabilities"]
    if not assets or assets <= 0 or not liabilities or liabilities <= 0:
        return None
    a, b, c, d, e = _ALTMAN_WEIGHTS
    working_capital = float(v["assets_current"] or 0) - float(v["liabilities_current"] or 0)
    return (
        a * working_capital / assets
        + b * float(v["retained_earnings"] or 0) / assets
        + c * float(v["operating_income"] or 0) / assets
        + d * market_cap / liabilities
        + e * float(v["revenue"] or 0) / assets
    )


def build_ticker_panel(
    data: TickerData, *, start: date, today: date | None = None
) -> list[PanelRow]:
    """Build one ticker's monthly point-in-time rows from ``start`` on.

    Args:
        data: The ticker's bars, splits, facts and S&P 500 entry date.
        start: First row date (rows dated before it are skipped).
        today: The current date. The running month's row is dated ``today``, and a
            forward window ending after ``today`` has no return yet. None means every
            bar is a completed month.

    Returns:
        Rows in date order. A row exists for each month with a bar and a bar 12 months
        earlier. ``forward_return`` needs the bar exactly 12 months later.
    """
    bars = {
        _month_index(bar.month): bar for bar in data.bars if bar.close > 0 and bar.adj_close > 0
    }
    splits = sorted(data.splits, key=lambda s: s.date)
    book = _FactBook(data.facts)
    rows: list[PanelRow] = []
    for index in sorted(bars):
        bar = bars[index]
        as_of = _month_end(bar.month)
        if today is not None:
            if bar.month > today:
                continue
            as_of = min(as_of, today)
        if as_of < start or index - _LOOKBACK_MONTHS not in bars:
            continue
        raw_price = bar.close * _split_factor(splits, as_of)
        features = {
            **_price_features(bars, index, raw_price),
            **_fundamental_features(book, splits, as_of, raw_price),
        }
        forward = bars.get(index + FORWARD_MONTHS)
        is_complete = forward is not None and (today is None or _month_end(forward.month) <= today)
        rows.append(
            PanelRow(
                ticker=data.ticker,
                as_of=as_of,
                features={column: features.get(column) for column in FEATURE_COLUMNS},
                forward_return=(
                    forward.adj_close / bar.adj_close - 1 if is_complete and forward else None
                ),
                in_training_population=(
                    data.clean_history
                    and data.sp500_added is not None
                    and data.sp500_added <= as_of
                ),
            )
        )
    return rows


def build_feature_matrix(rows: list[PanelRow]) -> FeatureMatrix:
    """Assemble panel rows into the versioned matrix (``None`` kept for missing values).

    Raises:
        FeatureBuildError: When ``rows`` is empty (a caller bug: an empty matrix would
            silently train or predict on nothing).
    """
    if not rows:
        raise FeatureBuildError("cannot build a feature matrix from zero rows")
    return FeatureMatrix(
        feature_set_version=FEATURE_SET_VERSION,
        columns=list(FEATURE_COLUMNS),
        tickers=[row.ticker for row in rows],
        as_of_dates=[row.as_of for row in rows],
        values=[[row.features.get(column) for column in FEATURE_COLUMNS] for row in rows],
    )
