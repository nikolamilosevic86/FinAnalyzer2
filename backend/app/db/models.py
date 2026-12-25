"""ORM models for all tables in design doc §5.2.

Column notes (from the design):
- ``company.cik`` is required for EDGAR joins; ``currency`` drives display
  conversion and the European data paths (§5.1.5).
- ``statement.filed_at`` enables point-in-time feature construction (§6.1).
- ``source`` columns make provenance queryable for contract tests (§5.1.2).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# JSONB/JSON columns hold arbitrary provider payloads.
JSONDict = dict[str, Any]


class Company(Base):
    """A tracked company in the investment universe."""

    __tablename__ = "company"

    ticker: Mapped[str] = mapped_column(String(20), primary_key=True)
    cik: Mapped[str | None] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(255))
    exchange: Mapped[str | None] = mapped_column(String(50))
    sector: Mapped[str | None] = mapped_column(String(100), index=True)
    industry: Mapped[str | None] = mapped_column(String(100))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    is_sp500: Mapped[bool] = mapped_column(Boolean, default=False)
    # S&P 500 entry date (point-in-time membership for ML training); None if not a member.
    sp500_added: Mapped[date | None] = mapped_column(Date)
    is_nasdaq100: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_eurostoxx50: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_dax: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class PriceDaily(Base):
    """Daily OHLCV bar for one ticker."""

    __tablename__ = "price_daily"
    __table_args__ = (
        Index("ix_price_daily_ticker_date", "ticker", "date"),
        UniqueConstraint("ticker", "date", name="uq_price_daily_ticker_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    date: Mapped[date] = mapped_column(Date)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    high: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    low: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    close: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    adj_close: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    # 64-bit: mega-cap/ETF share counts exceed the int32 max (2,147,483,647) —
    # e.g. RWAX traded 2.3B shares in one session.
    volume: Mapped[int] = mapped_column(BigInteger)


class FundamentalsSnapshot(Base):
    """Point-in-time snapshot of quote-level fundamentals for one ticker."""

    __tablename__ = "fundamentals_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    as_of: Mapped[date] = mapped_column(Date)
    json_payload: Mapped[JSONDict] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(50))

    __table_args__ = (UniqueConstraint("ticker", "as_of", name="uq_fundamentals_ticker_asof"),)


class Statement(Base):
    """A financial statement (income/balance/cashflow) for one period."""

    __tablename__ = "statement"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    period: Mapped[str] = mapped_column(String(20))  # e.g. "2024Q4", "FY2024"
    period_end: Mapped[date] = mapped_column(Date)
    stmt_type: Mapped[str] = mapped_column(String(20))  # income | balance | cashflow
    json_payload: Mapped[JSONDict] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(50))
    filed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("ticker", "period", "stmt_type", "source", name="uq_statement_dims"),
    )


class AnalystData(Base):
    """Analyst consensus snapshot for one ticker."""

    __tablename__ = "analyst_data"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    as_of: Mapped[date] = mapped_column(Date)
    consensus: Mapped[str | None] = mapped_column(String(20))
    mean_target: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    low_target: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    high_target: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    analyst_count: Mapped[int | None] = mapped_column(Integer)
    distribution_json: Mapped[JSONDict | None] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(50))

    __table_args__ = (UniqueConstraint("ticker", "as_of", "source", name="uq_analyst_dims"),)


class NewsItem(Base):
    """A news article tagged to one ticker."""

    __tablename__ = "news_item"

    news_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    publisher: Mapped[str | None] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(50))
    hash: Mapped[str] = mapped_column(String(64))

    __table_args__ = (UniqueConstraint("ticker", "hash", name="uq_news_ticker_hash"),)


class NewsSentiment(Base):
    """Sentiment scores for one news item."""

    __tablename__ = "news_sentiment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    news_id: Mapped[str] = mapped_column(String(64), ForeignKey("news_item.news_id"), index=True)
    doc_score: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    doc_label: Mapped[str] = mapped_column(String(10))
    aspects_json: Mapped[JSONDict | None] = mapped_column(JSON)
    model_name: Mapped[str] = mapped_column(String(100))
    model_version: Mapped[str] = mapped_column(String(100))
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Executive(Base):
    """A company officer or director."""

    __tablename__ = "executive"

    exec_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    name: Mapped[str] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(255))
    age: Mapped[int | None] = mapped_column(Integer)
    since: Mapped[int | None] = mapped_column(Integer)


class InsiderTx(Base):
    """An insider transaction (Form 3/4/5 or provider equivalent)."""

    __tablename__ = "insider_tx"

    tx_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    person: Mapped[str] = mapped_column(String(255))
    role: Mapped[str | None] = mapped_column(String(100))
    tx_type: Mapped[str] = mapped_column(String(20))  # buy | sell | other
    shares: Mapped[int | None] = mapped_column(Integer)
    value: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    tx_date: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(50))


class EarningsCalendar(Base):
    """Upcoming or historical earnings event for one ticker."""

    __tablename__ = "earnings_calendar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    earnings_date: Mapped[date] = mapped_column(Date)
    eps_estimate: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    revenue_estimate: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    hour: Mapped[str | None] = mapped_column(String(10))  # bmo | amc | dmh

    __table_args__ = (UniqueConstraint("ticker", "earnings_date", name="uq_earnings_dims"),)


class ValuationGraham(Base):
    """Graham intrinsic-value computation for one ticker (design §6.6)."""

    __tablename__ = "valuation_graham"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    as_of: Mapped[date] = mapped_column(Date)
    eps: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    growth_g: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    bond_yield_y: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    intrinsic_v: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    margin_of_safety: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    source: Mapped[str] = mapped_column(String(50))

    __table_args__ = (UniqueConstraint("ticker", "as_of", name="uq_graham_ticker_asof"),)


class BondYield(Base):
    """A bond-yield series observation (e.g. FRED AAA)."""

    __tablename__ = "bond_yield"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series: Mapped[str] = mapped_column(String(20))
    date: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(8, 4))

    __table_args__ = (UniqueConstraint("series", "date", name="uq_bond_yield_series_date"),)


class FxRate(Base):
    """A daily FX rate for one currency pair (e.g. EURUSD = 1.0842).

    Portfolio-level aggregates convert to the base currency via these
    daily rates (design §5.1.5 currency handling).
    """

    __tablename__ = "fx_rate"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pair: Mapped[str] = mapped_column(String(10))
    date: Mapped[date] = mapped_column(Date)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 8))

    __table_args__ = (UniqueConstraint("pair", "date", name="uq_fx_rate_pair_date"),)


class ModelOutput(Base):
    """One ML model's output for one ticker in one scoring run."""

    __tablename__ = "model_output"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    model_name: Mapped[str] = mapped_column(String(100))
    model_version: Mapped[str] = mapped_column(String(100))
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    probability: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    label: Mapped[str | None] = mapped_column(String(20))
    features_json: Mapped[JSONDict | None] = mapped_column(JSON)


class MlTrainingRun(Base):
    """One ML training attempt: its validation report and whether outputs were written."""

    __tablename__ = "ml_training_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    as_of: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # ok | below_gate | skipped
    passed_gate: Mapped[bool] = mapped_column(Boolean, default=False)
    model_name: Mapped[str] = mapped_column(String(100))
    model_version: Mapped[str | None] = mapped_column(String(100))
    mean_auc: Mapped[float | None] = mapped_column(Numeric(8, 6))
    rows_train: Mapped[int] = mapped_column(Integer, default=0)
    tickers_scored: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str | None] = mapped_column(Text)
    report_json: Mapped[JSONDict | None] = mapped_column(JSON)


class MlPriceMonthly(Base):
    """One month of long price history for ML training (Yahoo monthly chart, ``range=max``).

    ``close`` is split-adjusted to today's share basis, ``adj_close`` is also
    dividend-adjusted (total-return series), ``dividend`` is the cash paid per share
    in the month (today's basis). All in the listing currency.
    """

    __tablename__ = "ml_price_monthly"
    __table_args__ = (UniqueConstraint("ticker", "month", name="uq_ml_price_monthly_ticker_month"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"), index=True)
    month: Mapped[date] = mapped_column(Date)
    close: Mapped[float] = mapped_column(Numeric(18, 6))
    adj_close: Mapped[float] = mapped_column(Numeric(18, 6))
    high: Mapped[float | None] = mapped_column(Numeric(18, 6))
    dividend: Mapped[float] = mapped_column(Numeric(18, 6), default=0)


class SplitEvent(Base):
    """A stock split (``ratio`` new shares per old share, e.g. 4.0 for 4-for-1)."""

    __tablename__ = "split_event"
    __table_args__ = (UniqueConstraint("ticker", "date", name="uq_split_event_ticker_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"), index=True)
    date: Mapped[date] = mapped_column(Date)
    ratio: Mapped[float] = mapped_column(Numeric(18, 8))


class MlFundamental(Base):
    """A first-reported annual fact with its original filing date (point-in-time ML input).

    Unlike :class:`Statement` (latest restated values, latest filing date), each row is
    the value as the market first saw it, so a training row dated ``t`` only sees facts
    with ``filed_on`` ≤ t. Amounts are as reported (shares on the share basis of the
    filing date; currency units for money).
    """

    __tablename__ = "ml_fundamental"
    __table_args__ = (
        UniqueConstraint("ticker", "concept", "period_end", name="uq_ml_fundamental_fact"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"), index=True)
    concept: Mapped[str] = mapped_column(String(40))
    period_end: Mapped[date] = mapped_column(Date)
    value: Mapped[float] = mapped_column(Numeric(24, 6))
    filed_on: Mapped[date] = mapped_column(Date)


class AppSetting(Base):
    """A small key → JSON user setting (single-user v1, no auth)."""

    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[JSONDict] = mapped_column(JSON)


class Score(Base):
    """One pillar's score for one ticker in one run."""

    __tablename__ = "score"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    pillar: Mapped[str] = mapped_column(String(30))
    raw_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    normalized: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    weight: Mapped[Decimal | None] = mapped_column(Numeric(6, 4))
    rank: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (UniqueConstraint("ticker", "run_id", "pillar", name="uq_score_dims"),)


class CompositeScore(Base):
    """The aggregated composite score for one ticker in one run."""

    __tablename__ = "composite_score"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    score: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    grade: Mapped[str] = mapped_column(String(2))
    rank: Mapped[int] = mapped_column(Integer)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Display risk metrics frozen with the run (design §4.2): annualized 1y
    # volatility and dividend yield, both decimal fractions; NULL = N/A.
    annualized_vol: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    dividend_yield: Mapped[Decimal | None] = mapped_column(Numeric(8, 6), nullable=True)


class Portfolio(Base):
    """A saved portfolio from the MPT builder (design §4.4)."""

    __tablename__ = "portfolio"

    portfolio_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    params_json: Mapped[JSONDict] = mapped_column(JSON)
    universe: Mapped[str] = mapped_column(String(30))
    solver: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20))


class PortfolioHolding(Base):
    """One holding within a saved portfolio."""

    __tablename__ = "portfolio_holding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    portfolio_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("portfolio.portfolio_id"), index=True
    )
    ticker: Mapped[str] = mapped_column(String(20), ForeignKey("company.ticker"))
    weight: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    shares: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    sector: Mapped[str | None] = mapped_column(String(100))
    composite_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    exp_return: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    risk_contribution: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))


class PortfolioMetrics(Base):
    """Aggregate metrics for a saved portfolio."""

    __tablename__ = "portfolio_metrics"

    portfolio_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("portfolio.portfolio_id"),
        primary_key=True,
    )
    exp_return: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    exp_vol: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    sharpe: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    max_drawdown_hist: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    effective_n: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    binding_constraints_json: Mapped[JSONDict | None] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RefreshLog(Base):
    """Audit row for one ingestion/scoring run."""

    __tablename__ = "refresh_log"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    universe_size: Mapped[int | None] = mapped_column(Integer)
    per_pillar_status_json: Mapped[JSONDict | None] = mapped_column(JSON)


class ProviderHealth(Base):
    """Rolling health state for one provider/domain pair (§5.1.2)."""

    __tablename__ = "provider_health"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(50))
    domain: Mapped[str] = mapped_column(String(30))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="unknown")

    __table_args__ = (UniqueConstraint("provider", "domain", name="uq_provider_domain"),)
