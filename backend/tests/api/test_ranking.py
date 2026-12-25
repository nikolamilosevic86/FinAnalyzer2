"""Ranking & universe API tests (P2.7, design §7.2).

GET /ranking (sorted, paginated, filtered, ETag'd) and GET /universe
(explicit-list filter for the watchlist, index=europe). Uses the shared
``client`` fixture (tests/api/conftest.py) with the DB session override.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from app.db.models import Company
from app.scoring.runner import run_scoring

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import AsyncSession


async def _seed_and_score(session: AsyncSession) -> str:
    """Seed 5 companies and publish a scoring run; returns the run_id."""
    rows = [
        ("AAPL", "Apple", "Technology", 90.0),
        ("MSFT", "Microsoft", "Technology", 80.0),
        ("JPM", "JPMorgan", "Financials", 70.0),
        ("XOM", "ExxonMobil", "Energy", 60.0),
        ("WMT", "Walmart", "Consumer Staples", 50.0),
    ]
    pillar_scores: dict[str, dict[str, float]] = {}
    for ticker, name, sector, score in rows:
        session.add(
            Company(
                ticker=ticker,
                name=name,
                sector=sector,
                currency="USD",
                is_sp500=True,
            )
        )
        pillar_scores[ticker] = {"value": score, "quality": score, "graham": score}
    await session.commit()
    result = await run_scoring(session, pillar_scores)
    return result.run_id


def test_ranking_sorted_by_score_desc(client: TestClient, db_session: AsyncSession) -> None:
    """Rows come back highest-score first."""
    import asyncio

    run_id = asyncio.run(_seed_and_score(db_session))
    response = client.get("/api/v1/ranking")
    assert response.status_code == 200
    payload = response.json()
    scores = [row["score"] for row in payload["rows"]]
    assert scores == sorted(scores, reverse=True)
    assert payload["run_id"] == run_id


def test_pagination_bounded_page_size_max_200(client: TestClient, db_session: AsyncSession) -> None:
    """page_size is capped at 200; page/page_size are validated."""
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    ok = client.get("/api/v1/ranking", params={"page": 1, "page_size": 200})
    assert ok.status_code == 200
    too_big = client.get("/api/v1/ranking", params={"page": 1, "page_size": 201})
    assert too_big.status_code == 422
    too_small = client.get("/api/v1/ranking", params={"page": 0})
    assert too_small.status_code == 422


def test_filters_sector_min_score_universe(client: TestClient, db_session: AsyncSession) -> None:
    """sector / min_score / universe filters apply server-side."""
    import asyncio

    asyncio.run(_seed_and_score(db_session))

    tech = client.get("/api/v1/ranking", params={"sector": "Technology"})
    assert tech.status_code == 200
    assert {row["ticker"] for row in tech.json()["rows"]} == {"AAPL", "MSFT"}

    high = client.get("/api/v1/ranking", params={"min_score": 75})
    assert {row["ticker"] for row in high.json()["rows"]} == {"AAPL", "MSFT"}

    sp500 = client.get("/api/v1/ranking", params={"universe": "sp500"})
    assert len(sp500.json()["rows"]) == 5


def test_ticker_param_validated_against_universe(
    client: TestClient, db_session: AsyncSession
) -> None:
    """tickers= filter only returns known tickers; unknown ones are ignored."""
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    response = client.get("/api/v1/ranking", params={"tickers": "AAPL,FAKE"})
    assert response.status_code == 200
    assert {row["ticker"] for row in response.json()["rows"]} == {"AAPL"}


def test_etag_changes_when_run_changes(client: TestClient, db_session: AsyncSession) -> None:
    """The ETag is derived from the run_id — a new run changes it."""
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    etag_1 = client.get("/api/v1/ranking").headers.get("etag")

    new_scores = {
        "AAPL": {"value": 10.0, "quality": 10.0, "graham": 10.0},
        "MSFT": {"value": 90.0, "quality": 90.0, "graham": 90.0},
        "JPM": {"value": 50.0, "quality": 50.0, "graham": 50.0},
        "XOM": {"value": 40.0, "quality": 40.0, "graham": 40.0},
        "WMT": {"value": 30.0, "quality": 30.0, "graham": 30.0},
    }
    asyncio.run(run_scoring(db_session, new_scores))
    etag_2 = client.get("/api/v1/ranking").headers.get("etag")

    assert etag_1 is not None and etag_2 is not None
    assert etag_1 != etag_2


def test_inactive_tickers_excluded_from_ranking(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Delisted (inactive) companies never appear in the ranking."""
    import asyncio

    asyncio.run(_seed_and_score(db_session))

    async def deactivate() -> None:
        row = await db_session.get(Company, "WMT")
        assert row is not None
        row.active = False
        await db_session.commit()

    asyncio.run(deactivate())
    response = client.get("/api/v1/ranking")
    assert "WMT" not in {row["ticker"] for row in response.json()["rows"]}


def test_explicit_ticker_list_filter(client: TestClient, db_session: AsyncSession) -> None:
    """GET /universe?tickers=A,B,C powers the watchlist filter."""
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    response = client.get("/api/v1/universe", params={"tickers": "AAPL,JPM"})
    assert response.status_code == 200
    assert {row["ticker"] for row in response.json()["rows"]} == {"AAPL", "JPM"}


def test_universe_index_europe_filter(client: TestClient, db_session: AsyncSession) -> None:
    """index=europe returns only European names."""
    import asyncio

    async def seed() -> None:
        db_session.add(
            Company(
                ticker="ASML.AS",
                name="ASML",
                currency="EUR",
                is_eurostoxx50=True,
            )
        )
        await db_session.commit()

    asyncio.run(seed())
    response = client.get("/api/v1/universe", params={"index": "europe"})
    assert response.status_code == 200
    rows = response.json()["rows"]
    assert rows and all(row["ticker"] == "ASML.AS" for row in rows)


def test_ranking_includes_pillar_scores(client: TestClient, db_session: AsyncSession) -> None:
    """Each row carries its per-pillar scores for the breakdown UI."""
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    response = client.get("/api/v1/ranking")
    row = response.json()["rows"][0]
    assert "pillars" in row
    assert set(row["pillars"]) >= {"value", "quality", "graham"}


def test_ranking_includes_rank_change(client: TestClient, db_session: AsyncSession) -> None:
    """Rows carry ▲/▼ vs the previous published run (positive = improved)."""
    import asyncio

    async def seed() -> None:
        for ticker, name in (("AAA", "Alpha"), ("BBB", "Beta"), ("CCC", "Gamma")):
            db_session.add(Company(ticker=ticker, name=name, currency="USD"))
        await db_session.commit()

    asyncio.run(seed())
    asyncio.run(
        run_scoring(
            db_session,
            {
                "AAA": {"value": 90.0, "quality": 90.0, "graham": 90.0},
                "BBB": {"value": 80.0, "quality": 80.0, "graham": 80.0},
                "CCC": {"value": 70.0, "quality": 70.0, "graham": 70.0},
            },
        )
    )
    asyncio.run(
        run_scoring(
            db_session,
            {
                "AAA": {"value": 70.0, "quality": 70.0, "graham": 70.0},
                "BBB": {"value": 80.0, "quality": 80.0, "graham": 80.0},
                "CCC": {"value": 90.0, "quality": 90.0, "graham": 90.0},
            },
        )
    )

    response = client.get("/api/v1/ranking")
    assert response.status_code == 200
    changes = {row["ticker"]: row["rank_change"] for row in response.json()["rows"]}
    assert changes["CCC"] == 2  # rank 3 → 1
    assert changes["AAA"] == -2  # rank 1 → 3
    assert changes["BBB"] == 0  # rank 2 → 2


def test_ranking_universe_filters_use_index_flags(
    client: TestClient, db_session: AsyncSession
) -> None:
    """universe=sp500 keeps only S&P 500 members; europe uses the index flags."""
    import asyncio

    async def seed() -> None:
        db_session.add_all(
            [
                Company(ticker="AAPL", name="Apple", currency="USD", is_sp500=True),
                Company(ticker="SMALL", name="Small Cap", currency="USD", is_sp500=False),
                Company(ticker="SAP", name="SAP SE", currency="EUR", is_dax=True),
            ]
        )
        await db_session.commit()
        await run_scoring(
            db_session,
            {
                ticker: {"value": 50.0, "quality": 50.0, "graham": 50.0}
                for ticker in ("AAPL", "SMALL", "SAP")
            },
        )

    asyncio.run(seed())

    sp500 = client.get("/api/v1/ranking", params={"universe": "sp500"}).json()
    assert {row["ticker"] for row in sp500["rows"]} == {"AAPL"}
    europe = client.get("/api/v1/ranking", params={"universe": "europe"}).json()
    assert {row["ticker"] for row in europe["rows"]} == {"SAP"}  # no "." in ticker needed
    everything = client.get("/api/v1/ranking", params={"universe": "all"}).json()
    assert everything["total"] == 3


def test_ranking_rows_expose_risk_band_and_dividend_yield(
    client: TestClient, db_session: AsyncSession
) -> None:
    """Risk band / volatility / dividend yield come from the run; unknown → null."""
    import asyncio

    async def seed() -> None:
        db_session.add_all(
            [
                Company(ticker="VOL", name="Volatile", currency="USD"),
                Company(ticker="UNK", name="Unknown", currency="USD"),
            ]
        )
        await db_session.commit()
        await run_scoring(
            db_session,
            {t: {"value": 50.0, "quality": 50.0, "graham": 50.0} for t in ("VOL", "UNK")},
            metrics={"VOL": {"annualized_vol": 0.42, "dividend_yield": 0.012}},
        )

    asyncio.run(seed())

    rows = {row["ticker"]: row for row in client.get("/api/v1/ranking").json()["rows"]}
    assert rows["VOL"]["risk_band"] == "High"
    assert rows["VOL"]["annualized_vol"] == 0.42
    assert rows["VOL"]["dividend_yield"] == 0.012
    assert rows["UNK"]["risk_band"] is None
    assert rows["UNK"]["annualized_vol"] is None
    assert rows["UNK"]["dividend_yield"] is None


async def _add_prices(session: AsyncSession, ticker: str, closes: list[float]) -> None:
    from datetime import date, timedelta
    from decimal import Decimal

    from app.db.models import PriceDaily

    start = date(2026, 12, 1)
    for offset, close in enumerate(closes):
        value = Decimal(str(close))
        session.add(
            PriceDaily(
                ticker=ticker,
                date=start + timedelta(days=offset),
                open=value,
                high=value,
                low=value,
                close=value,
                adj_close=value,
                volume=1000,
            )
        )
    await session.commit()


async def _seed_unscored(session: AsyncSession) -> None:
    session.add(Company(ticker="NEW", name="Newco", currency="USD", is_sp500=True))
    session.add(Company(ticker="NOPX", name="No prices", currency="USD", is_sp500=True))
    await session.commit()
    await _add_prices(session, "NEW", [100.0, 110.0])


def test_unscored_rows_hidden_by_default(client: TestClient, db_session: AsyncSession) -> None:
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    asyncio.run(_seed_unscored(db_session))

    tickers = {row["ticker"] for row in client.get("/api/v1/ranking").json()["rows"]}

    assert "NEW" not in tickers


def test_include_unscored_appends_priced_companies_after_scored(
    client: TestClient, db_session: AsyncSession
) -> None:
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    asyncio.run(_seed_unscored(db_session))

    payload = client.get("/api/v1/ranking", params={"include_unscored": "true"}).json()

    rows = payload["rows"]
    assert [row["scored"] for row in rows] == [True] * 5 + [False]
    unscored = rows[-1]
    assert unscored["ticker"] == "NEW"
    assert unscored["score"] is None
    assert unscored["grade"] is None
    assert unscored["rank"] is None
    assert unscored["pillars"] == {}
    assert unscored["price"] == 110.0
    assert unscored["change_1d"] == pytest.approx(0.1)
    assert unscored["price_date"] == "2026-12-02"
    assert payload["scored_total"] == 5
    assert payload["total"] == 6
    assert "NOPX" not in {row["ticker"] for row in rows}


def test_scored_rows_carry_latest_price(client: TestClient, db_session: AsyncSession) -> None:
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    asyncio.run(_add_prices(db_session, "AAPL", [200.0, 190.0]))

    rows = client.get("/api/v1/ranking").json()["rows"]
    aapl = next(row for row in rows if row["ticker"] == "AAPL")

    assert aapl["scored"] is True
    assert aapl["price"] == 190.0
    assert aapl["change_1d"] == pytest.approx(-0.05)
    other = next(row for row in rows if row["ticker"] == "MSFT")
    assert other["price"] is None
    assert other["change_1d"] is None


def test_include_unscored_works_before_any_scoring_run(
    client: TestClient, db_session: AsyncSession
) -> None:
    import asyncio

    asyncio.run(_seed_unscored(db_session))

    payload = client.get("/api/v1/ranking", params={"include_unscored": "true"}).json()

    assert payload["run_id"] == ""
    assert payload["scored_total"] == 0
    assert [row["ticker"] for row in payload["rows"]] == ["NEW"]


def test_include_unscored_respects_universe_and_tickers_filters(
    client: TestClient, db_session: AsyncSession
) -> None:
    import asyncio

    asyncio.run(_seed_and_score(db_session))
    asyncio.run(_seed_unscored(db_session))

    europe = client.get(
        "/api/v1/ranking", params={"include_unscored": "true", "universe": "europe"}
    )
    listed = client.get("/api/v1/ranking", params={"include_unscored": "true", "tickers": "NEW"})

    assert europe.json()["rows"] == []
    assert [row["ticker"] for row in listed.json()["rows"]] == ["NEW"]


def test_universe_filter_nasdaq100_lists_only_members(
    client: TestClient, db_session: AsyncSession
) -> None:
    import asyncio

    asyncio.run(_seed_and_score(db_session))

    async def flag() -> None:
        aapl = await db_session.get(Company, "AAPL")
        assert aapl is not None
        aapl.is_nasdaq100 = True
        await db_session.commit()

    asyncio.run(flag())

    rows = client.get("/api/v1/ranking?universe=nasdaq100").json()["rows"]

    assert [row["ticker"] for row in rows] == ["AAPL"]
