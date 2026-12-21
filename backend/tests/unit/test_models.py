"""Database round-trip tests (P0.4).

Each table gets an insert/read test against a real database engine. Tests run
on SQLite in-memory for speed; CI runs the same suite against a Postgres
service container (working agreement §1: no mocked DB tests — these tests
exercise real SQL against a real engine).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from app.db.models import (
    AnalystData,
    BondYield,
    Company,
    CompositeScore,
    EarningsCalendar,
    Executive,
    FundamentalsSnapshot,
    InsiderTx,
    ModelOutput,
    NewsItem,
    NewsSentiment,
    Portfolio,
    PortfolioHolding,
    PortfolioMetrics,
    PriceDaily,
    ProviderHealth,
    RefreshLog,
    Score,
    Statement,
    ValuationGraham,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def test_company_roundtrip(db_session: AsyncSession) -> None:
    """Company persists with currency and index flags."""
    db_session.add(
        Company(
            ticker="NVDA",
            cik="0001045810",
            name="NVIDIA Corporation",
            exchange="NASDAQ",
            sector="Technology",
            currency="USD",
            is_sp500=True,
        )
    )
    await db_session.commit()

    row = await db_session.get(Company, "NVDA")
    assert row is not None
    assert row.cik == "0001045810"
    assert row.currency == "USD"
    assert row.is_sp500 is True
    assert row.active is True


async def test_price_daily_roundtrip(db_session: AsyncSession) -> None:
    """Price bar persists with decimal precision."""
    db_session.add(Company(ticker="MSFT", name="Microsoft"))
    db_session.add(
        PriceDaily(
            ticker="MSFT",
            date=date(2026, 12, 19),
            open=Decimal("510.00"),
            high=Decimal("515.20"),
            low=Decimal("508.10"),
            close=Decimal("512.10"),
            adj_close=Decimal("511.85"),
            volume=21_500_000,
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(select(PriceDaily).where(PriceDaily.ticker == "MSFT"))
    ).scalar_one()
    assert row.close == Decimal("512.10")
    assert row.date == date(2026, 12, 19)


async def test_fundamentals_snapshot_roundtrip(db_session: AsyncSession) -> None:
    """Snapshot persists JSON payload with source provenance."""
    db_session.add(Company(ticker="AAPL", name="Apple"))
    db_session.add(
        FundamentalsSnapshot(
            ticker="AAPL",
            as_of=date(2026, 12, 19),
            json_payload={"pe_ratio": 38.2, "market_cap": 3_500_000_000_000},
            source="yfinance",
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(
            select(FundamentalsSnapshot).where(FundamentalsSnapshot.ticker == "AAPL")
        )
    ).scalar_one()
    assert row.json_payload["pe_ratio"] == 38.2
    assert row.source == "yfinance"


async def test_statement_roundtrip_with_filed_at(db_session: AsyncSession) -> None:
    """Statement persists with filing date for point-in-time features (§6.1)."""
    db_session.add(Company(ticker="XOM", name="Exxon Mobil"))
    db_session.add(
        Statement(
            ticker="XOM",
            period="FY2024",
            period_end=date(2024, 12, 31),
            stmt_type="income",
            json_payload={"total_revenue": 349585000000},
            source="edgar",
            filed_at=datetime(2025, 2, 26, 14, 30, tzinfo=UTC),
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(
            select(Statement).where(Statement.ticker == "XOM", Statement.period == "FY2024")
        )
    ).scalar_one()
    assert row.filed_at is not None
    assert row.filed_at.year == 2025
    assert row.json_payload["total_revenue"] == 349585000000


async def test_analyst_data_roundtrip(db_session: AsyncSession) -> None:
    """Analyst consensus persists with distribution JSON."""
    db_session.add(Company(ticker="JPM", name="JPMorgan Chase"))
    db_session.add(
        AnalystData(
            ticker="JPM",
            as_of=date(2026, 12, 19),
            consensus="Buy",
            mean_target=Decimal("305.00"),
            low_target=Decimal("240.00"),
            high_target=Decimal("340.00"),
            analyst_count=42,
            distribution_json={"strong_buy": 18, "buy": 15, "hold": 7, "sell": 2},
            source="finnhub",
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(select(AnalystData).where(AnalystData.ticker == "JPM"))
    ).scalar_one()
    assert row.consensus == "Buy"
    assert row.distribution_json is not None
    assert row.distribution_json["strong_buy"] == 18


async def test_news_item_roundtrip(db_session: AsyncSession) -> None:
    """News item persists with dedup hash."""
    db_session.add(Company(ticker="TSLA", name="Tesla"))
    db_session.add(
        NewsItem(
            news_id="n-123",
            ticker="TSLA",
            published_at=datetime(2026, 12, 20, 15, 30, tzinfo=UTC),
            title="Tesla beats Q4 estimates",
            url="https://example.com/tesla-q4",
            publisher="Example News",
            source="finnhub",
            hash="abc123def456",
        )
    )
    await db_session.commit()

    row = await db_session.get(NewsItem, "n-123")
    assert row is not None
    assert row.hash == "abc123def456"


async def test_news_sentiment_roundtrip(db_session: AsyncSession) -> None:
    """Sentiment scores persist with model version and aspects."""
    db_session.add(Company(ticker="TSLA", name="Tesla"))
    db_session.add(
        NewsItem(
            news_id="n-124",
            ticker="TSLA",
            published_at=datetime(2026, 12, 20, 16, 0, tzinfo=UTC),
            title="Tesla deliveries miss",
            url="https://example.com/tesla-miss",
            source="finnhub",
            hash="def456abc123",
        )
    )
    db_session.add(
        NewsSentiment(
            news_id="n-124",
            doc_score=Decimal("-0.55"),
            doc_label="negative",
            aspects_json={"Guidance": -0.7, "Earnings": -0.3},
            model_name="finbert",
            model_version="prosus-1.0",
            scored_at=datetime(2026, 12, 20, 16, 5, tzinfo=UTC),
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(select(NewsSentiment).where(NewsSentiment.news_id == "n-124"))
    ).scalar_one()
    assert row.doc_score == Decimal("-0.55")
    assert row.aspects_json is not None
    assert row.aspects_json["Guidance"] == -0.7


async def test_executive_and_insider_roundtrip(db_session: AsyncSession) -> None:
    """Executives and insider transactions persist."""
    db_session.add(Company(ticker="NVDA", name="NVIDIA"))
    db_session.add(Executive(ticker="NVDA", name="Jensen Huang", title="CEO", since=1991))
    db_session.add(
        InsiderTx(
            ticker="NVDA",
            person="Jensen Huang",
            role="CEO",
            tx_type="sell",
            shares=120_000,
            value=Decimal("21_400_000.00"),
            tx_date=date(2026, 11, 14),
            source="edgar",
        )
    )
    await db_session.commit()

    exec_row = (
        await db_session.execute(select(Executive).where(Executive.ticker == "NVDA"))
    ).scalar_one()
    assert exec_row.since == 1991

    tx_row = (
        await db_session.execute(select(InsiderTx).where(InsiderTx.ticker == "NVDA"))
    ).scalar_one()
    assert tx_row.tx_type == "sell"


async def test_earnings_calendar_roundtrip(db_session: AsyncSession) -> None:
    """Earnings event persists with estimates."""
    db_session.add(Company(ticker="AMD", name="AMD"))
    db_session.add(
        EarningsCalendar(
            ticker="AMD",
            earnings_date=date(2027, 1, 27),
            eps_estimate=Decimal("1.35"),
            revenue_estimate=Decimal("8_600_000_000"),
            hour="amc",
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(select(EarningsCalendar).where(EarningsCalendar.ticker == "AMD"))
    ).scalar_one()
    assert row.hour == "amc"
    assert row.eps_estimate == Decimal("1.35")


async def test_valuation_graham_roundtrip(db_session: AsyncSession) -> None:
    """Graham valuation persists with all inputs (design §6.6)."""
    db_session.add(Company(ticker="KO", name="Coca-Cola"))
    db_session.add(
        ValuationGraham(
            ticker="KO",
            as_of=date(2026, 12, 19),
            eps=Decimal("2.88"),
            growth_g=Decimal("5.0"),
            bond_yield_y=Decimal("5.2"),
            intrinsic_v=Decimal("62.83"),
            price=Decimal("63.50"),
            margin_of_safety=Decimal("-0.0107"),
            source="internal",
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(select(ValuationGraham).where(ValuationGraham.ticker == "KO"))
    ).scalar_one()
    assert row.intrinsic_v == Decimal("62.83")
    assert row.margin_of_safety == Decimal("-0.0107")


async def test_bond_yield_roundtrip(db_session: AsyncSession) -> None:
    """Bond yield series observation persists."""
    db_session.add(BondYield(series="AAA", date=date(2026, 12, 19), value=Decimal("5.21")))
    await db_session.commit()

    row = (
        await db_session.execute(select(BondYield).where(BondYield.series == "AAA"))
    ).scalar_one()
    assert row.value == Decimal("5.21")


async def test_model_output_roundtrip(db_session: AsyncSession) -> None:
    """ML model output persists with SHAP features."""
    db_session.add(Company(ticker="NVDA", name="NVIDIA"))
    db_session.add(
        ModelOutput(
            ticker="NVDA",
            model_name="milosevic_rf",
            model_version="2026Q4-abc123",
            run_at=datetime(2026, 12, 21, 6, 0, tzinfo=UTC),
            probability=Decimal("0.81"),
            label="BUY",
            features_json={"top_features": ["roe", "momentum_12m", "pe_sector_z"]},
        )
    )
    await db_session.commit()

    row = (
        await db_session.execute(select(ModelOutput).where(ModelOutput.ticker == "NVDA"))
    ).scalar_one()
    assert row.probability == Decimal("0.81")
    assert row.label == "BUY"


async def test_score_and_composite_roundtrip(db_session: AsyncSession) -> None:
    """Pillar scores and composite score persist per run."""
    db_session.add(Company(ticker="MSFT", name="Microsoft"))
    db_session.add(
        Score(
            ticker="MSFT",
            run_id="run-2026-12-21",
            pillar="quality",
            raw_value=Decimal("8"),
            normalized=Decimal("88.00"),
            weight=Decimal("0.22"),
            rank=3,
        )
    )
    db_session.add(
        CompositeScore(
            ticker="MSFT",
            run_id="run-2026-12-21",
            score=Decimal("84.00"),
            grade="A",
            rank=2,
            computed_at=datetime(2026, 12, 21, 6, 5, tzinfo=UTC),
        )
    )
    await db_session.commit()

    score_row = (
        await db_session.execute(
            select(Score).where(Score.ticker == "MSFT", Score.run_id == "run-2026-12-21")
        )
    ).scalar_one()
    assert score_row.pillar == "quality"

    composite_row = (
        await db_session.execute(select(CompositeScore).where(CompositeScore.ticker == "MSFT"))
    ).scalar_one()
    assert composite_row.grade == "A"


async def test_portfolio_roundtrip(db_session: AsyncSession) -> None:
    """Portfolio with holdings and metrics persists."""
    db_session.add(Company(ticker="MSFT", name="Microsoft"))
    db_session.add(
        Portfolio(
            portfolio_id="pf-001",
            created_at=datetime(2026, 12, 21, 12, 0, tzinfo=UTC),
            params_json={"n_stocks": 15, "risk_profile": "balanced"},
            universe="sp500",
            solver="cvxpy-osqp",
            status="complete",
        )
    )
    db_session.add(
        PortfolioHolding(
            portfolio_id="pf-001",
            ticker="MSFT",
            weight=Decimal("0.098"),
            shares=Decimal("100"),
            sector="Technology",
            composite_score=Decimal("84.00"),
            risk_contribution=Decimal("0.11"),
        )
    )
    db_session.add(
        PortfolioMetrics(
            portfolio_id="pf-001",
            exp_return=Decimal("0.118"),
            exp_vol=Decimal("0.139"),
            sharpe=Decimal("0.71"),
            max_drawdown_hist=Decimal("-0.182"),
            effective_n=Decimal("11.2"),
            binding_constraints_json=["sector_cap:Technology"],
            computed_at=datetime(2026, 12, 21, 12, 1, tzinfo=UTC),
        )
    )
    await db_session.commit()

    holding = (
        await db_session.execute(
            select(PortfolioHolding).where(PortfolioHolding.portfolio_id == "pf-001")
        )
    ).scalar_one()
    assert holding.weight == Decimal("0.098")

    metrics = await db_session.get(PortfolioMetrics, "pf-001")
    assert metrics is not None
    assert metrics.sharpe == Decimal("0.71")


async def test_refresh_log_and_provider_health_roundtrip(db_session: AsyncSession) -> None:
    """Refresh audit log and provider health persist."""
    db_session.add(
        RefreshLog(
            run_id="run-2026-12-21",
            started_at=datetime(2026, 12, 21, 2, 0, tzinfo=UTC),
            finished_at=datetime(2026, 12, 21, 5, 40, tzinfo=UTC),
            universe_size=3100,
            per_pillar_status_json={"prices": "ok", "news": "ok"},
        )
    )
    db_session.add(
        ProviderHealth(
            provider="yfinance",
            domain="prices",
            last_success_at=datetime(2026, 12, 21, 5, 0, tzinfo=UTC),
            consecutive_failures=0,
            status="healthy",
        )
    )
    await db_session.commit()

    log_row = await db_session.get(RefreshLog, "run-2026-12-21")
    assert log_row is not None
    assert log_row.universe_size == 3100

    health_row = (
        await db_session.execute(
            select(ProviderHealth).where(ProviderHealth.provider == "yfinance")
        )
    ).scalar_one()
    assert health_row.status == "healthy"
