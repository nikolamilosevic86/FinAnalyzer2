"""Score breakdown + analysis API tests (P5.3, design §7.2, §4.3.3).

``GET /company/{ticker}/score-breakdown`` lists all six pillars with raw
inputs (every number traceable — §4.3.3), including SHAP contributions
and model versions for the ML pillar. ``GET /company/{ticker}/analysis``
powers the short-term (calendar catalysts) and long-term (model votes)
tabs with structured payloads; the narrative lands in P6.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest
from app.db.models import (
    AnalystData,
    Company,
    EarningsCalendar,
    FundamentalsSnapshot,
    ModelOutput,
    NewsItem,
    NewsSentiment,
    Statement,
    ValuationGraham,
)
from app.scoring.runner import run_scoring

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession

_FUTURE_EARNINGS = date.today() + timedelta(days=30)


async def _seed(session: AsyncSession) -> None:
    """Full-data company (AAPL), partial peers, and a bare company (JPM)."""
    session.add_all(
        [
            Company(ticker="AAPL", name="Apple", sector="Technology", currency="USD"),
            Company(ticker="MSFT", name="Microsoft", sector="Technology", currency="USD"),
            Company(ticker="GOOG", name="Alphabet", sector="Technology", currency="USD"),
            Company(ticker="JPM", name="JPMorgan", sector="Financials", currency="USD"),
        ]
    )
    await session.flush()

    # Scoring run: all six pillars for AAPL, three for the peers.
    await run_scoring(
        session,
        {
            "AAPL": {
                "ml": 70.0,
                "value": 60.0,
                "quality": 80.0,
                "graham": 65.0,
                "sentiment": 55.0,
                "analysts": 50.0,
            },
            "MSFT": {"value": 70.0, "quality": 70.0, "graham": 50.0},
            "GOOG": {"value": 60.0, "quality": 60.0, "graham": 40.0},
        },
    )

    # ML model outputs with SHAP payloads (provenance per model).
    now = datetime.now(tz=UTC)
    session.add_all(
        [
            ModelOutput(
                ticker="AAPL",
                model_name="random_forest",
                model_version="random_forest-abc12345",
                run_at=now,
                probability=Decimal("0.81"),
                label="BUY",
                features_json={
                    "shap_top5": [
                        {"feature": "roe", "contribution": 0.12},
                        {"feature": "momentum_12m", "contribution": 0.08},
                    ],
                    "feature_set_version": "features-v1",
                },
            ),
            ModelOutput(
                ticker="AAPL",
                model_name="lightgbm",
                model_version="lightgbm-def67890",
                run_at=now,
                probability=Decimal("0.55"),
                label="HOLD",
                features_json={
                    "shap_top5": [{"feature": "pe_z", "contribution": -0.05}],
                    "feature_set_version": "features-v1",
                },
            ),
        ]
    )

    # Fundamentals snapshot (value-pillar raw inputs).
    session.add(
        FundamentalsSnapshot(
            ticker="AAPL",
            as_of=date.today(),
            json_payload={
                "ticker": "AAPL",
                "currency": "USD",
                "pe_ratio": 20.0,
                "pb_ratio": 40.0,
                "ps_ratio": 6.0,
                "dividend_yield": 0.005,
            },
            source="yfinance",
        )
    )

    # Graham valuation with all inputs.
    session.add(
        ValuationGraham(
            ticker="AAPL",
            as_of=date.today(),
            eps=Decimal("6.00"),
            growth_g=Decimal("10.00"),
            bond_yield_y=Decimal("4.40"),
            intrinsic_v=Decimal("150.00"),
            price=Decimal("102"),
            margin_of_safety=Decimal("0.32"),
            source="graham",
        )
    )

    # Analyst snapshot.
    session.add(
        AnalystData(
            ticker="AAPL",
            as_of=date.today(),
            consensus="buy",
            mean_target=Decimal("120"),
            low_target=Decimal("90"),
            high_target=Decimal("150"),
            analyst_count=12,
            distribution_json={
                "strong_buy": 5,
                "buy": 4,
                "hold": 2,
                "sell": 1,
                "strong_sell": 0,
            },
            source="finnhub",
        )
    )

    # Statements: two annual periods; one row per (period, stmt_type) with
    # all concepts grouped in the payload (matches the statement table's
    # unique constraint on ticker/period/stmt_type/source).
    fy2024: dict[str, dict[str, float]] = {
        "income": {"NetIncomeLoss": 1000, "Revenues": 50000, "GrossProfit": 15000},
        "balance": {
            "Assets": 20000,
            "AssetsCurrent": 8000,
            "LiabilitiesCurrent": 4000,
            "LongTermDebtNoncurrent": 5000,
            "CommonStockSharesOutstanding": 1_000_000,
        },
        "cashflow": {"NetCashProvidedByUsedInOperatingActivities": 1500},
    }
    fy2023: dict[str, dict[str, float]] = {
        "income": {"NetIncomeLoss": 800, "Revenues": 45000, "GrossProfit": 13000},
        "balance": {
            "Assets": 18000,
            "AssetsCurrent": 7000,
            "LiabilitiesCurrent": 4500,
            "LongTermDebtNoncurrent": 6000,
            "CommonStockSharesOutstanding": 1_100_000,
        },
        "cashflow": {"NetCashProvidedByUsedInOperatingActivities": 1200},
    }
    for period, period_end, values, filed in (
        ("FY2024", "2024-12-31", fy2024, datetime(2025, 2, 15, tzinfo=UTC)),
        ("FY2023", "2023-12-31", fy2023, datetime(2024, 2, 15, tzinfo=UTC)),
    ):
        for stmt_type, concepts in values.items():
            session.add(
                Statement(
                    ticker="AAPL",
                    period=period,
                    period_end=date.fromisoformat(period_end),
                    stmt_type=stmt_type,
                    json_payload={
                        "ticker": "AAPL",
                        "period": period,
                        "period_end": period_end,
                        "stmt_type": stmt_type,
                        "values": concepts,
                    },
                    source="edgar",
                    filed_at=filed,
                )
            )

    # Scored news (sentiment-pillar inputs).
    for i, (days_ago, score, label) in enumerate(
        [(1, 0.5, "pos"), (3, -0.2, "neg"), (5, 0.1, "neu")]
    ):
        news_id = f"AAPL-{i}"
        published = datetime.now(tz=UTC) - timedelta(days=days_ago)
        session.add(
            NewsItem(
                news_id=news_id,
                ticker="AAPL",
                published_at=published,
                title=f"Apple headline {i}",
                url=f"https://example.com/{i}",
                source="finnhub",
                hash=f"hash-{i}",
            )
        )
        session.add(
            NewsSentiment(
                news_id=news_id,
                doc_score=Decimal(str(score)),
                doc_label=label,
                aspects_json={
                    "aspects": [{"aspect": "Earnings", "polarity": score, "relevance": 0.9}]
                },
                model_name="finbert",
                model_version="ProsusAI/finbert",
                scored_at=published + timedelta(hours=1),
            )
        )

    # Upcoming earnings (short-term catalyst).
    session.add(
        EarningsCalendar(
            ticker="AAPL",
            earnings_date=_FUTURE_EARNINGS,
            eps_estimate=Decimal("2.35"),
            revenue_estimate=Decimal("124000000000"),
            hour="amc",
        )
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Score breakdown
# ---------------------------------------------------------------------------


def test_breakdown_lists_all_six_pillars_with_inputs(
    client: TestClient, db_session: AsyncSession
) -> None:
    """All six pillars appear in canonical order, each with raw inputs."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/score-breakdown")
    assert response.status_code == 200
    payload = response.json()

    pillars = {p["pillar"]: p for p in payload["pillars"]}
    assert set(pillars) == {"ml", "value", "quality", "graham", "sentiment", "analysts"}

    composite = payload["composite"]
    assert composite is not None
    assert composite["grade"] in ("A", "B", "C", "D", "E")
    assert composite["rank"] == 1  # AAPL has the most pillars → highest composite

    # Raw inputs per pillar (§4.3.3: every number traceable).
    assert pillars["graham"]["inputs"]["eps"] == 6.0
    assert pillars["graham"]["inputs"]["intrinsic_v"] == 150.0
    assert pillars["graham"]["inputs"]["margin_of_safety"] == 0.32
    assert pillars["analysts"]["inputs"]["analyst_count"] == 12
    assert pillars["value"]["inputs"]["pe_ratio"] == 20.0
    assert pillars["quality"]["inputs"]["total"] == 8
    assert pillars["quality"]["inputs"]["missing"] == []
    assert pillars["sentiment"]["inputs"]["coverage_count"] == 3

    # Seeded pillars carry their normalized score + weight from the run.
    assert pillars["graham"]["normalized"] == 65.0
    assert pillars["graham"]["weight"] == pytest.approx(0.16)


def test_breakdown_includes_shap_and_model_versions(
    client: TestClient, db_session: AsyncSession
) -> None:
    """The ML pillar exposes per-model versions, probabilities, and SHAP."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/score-breakdown")
    assert response.status_code == 200
    pillars = {p["pillar"]: p for p in response.json()["pillars"]}

    models = {m["model_name"]: m for m in pillars["ml"]["inputs"]["models"]}
    assert set(models) == {"random_forest", "lightgbm"}

    rf = models["random_forest"]
    assert rf["model_version"] == "random_forest-abc12345"
    assert rf["probability"] == pytest.approx(0.81)
    assert rf["label"] == "BUY"
    shap = rf["shap_top5"]
    assert shap
    assert all("feature" in entry and "contribution" in entry for entry in shap)
    assert shap[0]["feature"] == "roe"  # magnitude-sorted order preserved


def test_breakdown_missing_data_shows_reasons(client: TestClient, db_session: AsyncSession) -> None:
    """A company with no data: all pillars present, each N/A with reason."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/JPM/score-breakdown")
    assert response.status_code == 200
    payload = response.json()

    assert payload["composite"] is None
    pillars = {p["pillar"]: p for p in payload["pillars"]}
    assert set(pillars) == {"ml", "value", "quality", "graham", "sentiment", "analysts"}
    for pillar in pillars.values():
        assert pillar["normalized"] is None
        assert pillar["reason"]


# ---------------------------------------------------------------------------
# Analysis (structured part; narrative lands in P6)
# ---------------------------------------------------------------------------


def test_analysis_short_term_catalysts_from_calendar(
    client: TestClient, db_session: AsyncSession
) -> None:
    """The short-term tab lists upcoming earnings from the calendar."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/analysis")
    assert response.status_code == 200
    short = response.json()["short_term"]

    events = short["upcoming_earnings"]
    assert len(events) == 1
    assert events[0]["earnings_date"] == _FUTURE_EARNINGS.isoformat()
    assert events[0]["eps_estimate"] == 2.35
    assert events[0]["hour"] == "amc"

    snapshot = short["sentiment_snapshot"]
    assert snapshot is not None
    assert snapshot["coverage_count"] == 3
    assert "risk_flag" in snapshot
    # Net-positive recent news must move the pillar off the neutral 50 placeholder.
    assert snapshot["pillar_score"] != 50.0


def test_analysis_long_term_model_votes(client: TestClient, db_session: AsyncSession) -> None:
    """The long-term tab carries model votes and the composite summary."""
    asyncio.run(_seed(db_session))
    response = client.get("/api/v1/company/AAPL/analysis")
    assert response.status_code == 200
    long_term = response.json()["long_term"]

    votes = {v["model_name"]: v for v in long_term["model_votes"]}
    assert set(votes) == {"random_forest", "lightgbm"}
    assert votes["random_forest"]["probability"] == pytest.approx(0.81)
    assert votes["random_forest"]["label"] == "BUY"
    assert votes["random_forest"]["model_version"] == "random_forest-abc12345"

    composite = long_term["composite"]
    assert composite is not None
    assert composite["grade"] in ("A", "B", "C", "D", "E")
    assert long_term["pillar_scores"]["graham"] == 65.0


def test_analysis_and_breakdown_404_unknown_ticker(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Unknown tickers → 404 with a generic message on both endpoints."""
    asyncio.run(_seed(db_session))
    breakdown = client.get("/api/v1/company/FAKE/score-breakdown")
    analysis = client.get("/api/v1/company/FAKE/analysis")
    assert breakdown.status_code == 404
    assert analysis.status_code == 404
    assert breakdown.json()["detail"] == "Company not found"
    assert analysis.json()["detail"] == "Company not found"


def test_breakdown_includes_rank_change(client: TestClient, db_session: AsyncSession) -> None:
    """The composite summary carries ▲/▼ vs the previous published run."""
    asyncio.run(_seed(db_session))

    async def second_run() -> None:
        # AAPL drops behind MSFT and GOOG on the pillars they share.
        await run_scoring(
            db_session,
            {
                "AAPL": {"value": 10.0, "quality": 10.0, "graham": 10.0},
                "MSFT": {"value": 90.0, "quality": 90.0, "graham": 90.0},
                "GOOG": {"value": 80.0, "quality": 80.0, "graham": 80.0},
            },
        )

    asyncio.run(second_run())
    response = client.get("/api/v1/company/AAPL/score-breakdown")
    assert response.status_code == 200
    composite = response.json()["composite"]
    assert composite is not None
    assert composite["rank"] == 3  # behind MSFT and GOOG in run 2
    assert composite["rank_change"] == -2  # rank 1 → 3
