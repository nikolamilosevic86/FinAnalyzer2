"""Derived fundamentals tests: snapshots computed from stored prices + statements.

When the Yahoo quote endpoint is unavailable, valuation multiples are
derived from the latest close and the latest annual EDGAR statement
(design §4.3 data-gap rules: never fabricate — omit what can't be computed).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from app.db.models import Company, FundamentalsSnapshot, PriceDaily, Statement
from app.ingestion.base import RateLimitError
from app.sync import derived_fundamentals
from app.sync.derived_fundamentals import derive_fundamentals, derived_fundamentals_job
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_TODAY = date.today()


class StubDividends:
    """Dividends provider returning canned rows or raising."""

    name = "stub-dividends"

    def __init__(self, rows: dict[str, list[dict[str, Any]] | Exception]) -> None:
        self._rows = rows
        self.calls: list[str] = []

    async def get_dividends(self, ticker: str) -> list[dict[str, Any]]:
        self.calls.append(ticker)
        outcome = self._rows.get(ticker, [])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _statement(ticker: str, period: str, end: str, stmt_type: str, values: dict[str, Any]) -> Any:
    return Statement(
        ticker=ticker,
        period=period,
        period_end=date.fromisoformat(end),
        stmt_type=stmt_type,
        json_payload={
            "ticker": ticker,
            "period": period,
            "period_end": end,
            "stmt_type": stmt_type,
            "values": values,
        },
        source="edgar",
    )


def _bar(ticker: str, day: date, close: str, adj_close: str | None = None) -> PriceDaily:
    return PriceDaily(
        ticker=ticker,
        date=day,
        open=Decimal(close),
        high=Decimal(close),
        low=Decimal(close),
        close=Decimal(close),
        adj_close=Decimal(adj_close or close),
        volume=1000,
    )


async def _seed_company(
    session: AsyncSession,
    ticker: str = "AAPL",
    *,
    eps: float = 5.0,
    equity: float = 500.0,
    currency: str = "USD",
) -> None:
    session.add(Company(ticker=ticker, name=ticker, sector="Technology", currency=currency))
    # Older close first; the latest close (100) must win, and close beats adj_close.
    session.add(_bar(ticker, _TODAY - timedelta(days=1), "90"))
    session.add(_bar(ticker, _TODAY, "100", adj_close="99"))
    for period, end, scale in (("FY2026", "2026-09-30", 1.0), ("FY2025", "2025-09-30", 0.5)):
        session.add(
            _statement(
                ticker,
                period,
                end,
                "income",
                {"Revenues": 2000.0 * scale, "EarningsPerShareDiluted": eps * scale},
            )
        )
        session.add(
            _statement(
                ticker,
                period,
                end,
                "balance",
                {"StockholdersEquity": equity * scale, "CommonStockSharesOutstanding": 100.0},
            )
        )
    await session.commit()


async def _snapshot(session: AsyncSession, ticker: str = "AAPL") -> FundamentalsSnapshot:
    return (
        await session.execute(
            select(FundamentalsSnapshot).where(FundamentalsSnapshot.ticker == ticker)
        )
    ).scalar_one()


async def test_derive_computes_ratios_from_latest_close_and_annual_statement(
    db_session: AsyncSession,
) -> None:
    """P/E, market cap, P/S, P/B and book value use the latest close + latest FY."""
    await _seed_company(db_session)

    result = await derive_fundamentals(db_session, ["AAPL"])

    assert result.succeeded == ["AAPL"]
    snapshot = await _snapshot(db_session)
    assert snapshot.as_of == _TODAY
    assert snapshot.source == "derived"
    payload = snapshot.json_payload
    assert payload["ticker"] == "AAPL"
    assert payload["currency"] == "USD"
    assert payload["sector"] == "Technology"
    assert payload["eps_ttm"] == pytest.approx(5.0)
    assert payload["pe_ratio"] == pytest.approx(20.0)
    assert payload["market_cap"] == pytest.approx(10_000.0)
    assert payload["ps_ratio"] == pytest.approx(5.0)
    assert payload["pb_ratio"] == pytest.approx(20.0)
    assert payload["book_value"] == pytest.approx(5.0)
    assert "dividend_yield" not in payload


async def test_derive_negative_eps_omits_pe_ratio(db_session: AsyncSession) -> None:
    """A loss-making company has no meaningful P/E — omitted, never negative or 0."""
    await _seed_company(db_session, eps=-2.0)

    await derive_fundamentals(db_session, ["AAPL"])

    payload = (await _snapshot(db_session)).json_payload
    assert "pe_ratio" not in payload
    assert payload["eps_ttm"] == pytest.approx(-2.0)
    assert payload["market_cap"] == pytest.approx(10_000.0)


async def test_derive_non_positive_equity_omits_pb_and_book_value(
    db_session: AsyncSession,
) -> None:
    """Negative equity makes P/B meaningless — omitted."""
    await _seed_company(db_session, equity=-50.0)

    await derive_fundamentals(db_session, ["AAPL"])

    payload = (await _snapshot(db_session)).json_payload
    assert "pb_ratio" not in payload
    assert "book_value" not in payload


async def test_derive_does_not_overwrite_todays_provider_snapshot(
    db_session: AsyncSession,
) -> None:
    """A yfinance snapshot for today is authoritative and left untouched."""
    await _seed_company(db_session)
    db_session.add(
        FundamentalsSnapshot(
            ticker="AAPL",
            as_of=_TODAY,
            json_payload={"ticker": "AAPL", "currency": "USD", "pe_ratio": 31.0},
            source="yfinance",
        )
    )
    await db_session.commit()

    result = await derive_fundamentals(db_session, ["AAPL"])

    assert "AAPL" in result.skipped
    snapshot = await _snapshot(db_session)
    assert snapshot.source == "yfinance"
    assert snapshot.json_payload == {"ticker": "AAPL", "currency": "USD", "pe_ratio": 31.0}


async def test_derive_refreshes_todays_derived_snapshot(db_session: AsyncSession) -> None:
    """Re-running on the same day updates the derived row (idempotent upsert)."""
    await _seed_company(db_session)
    await derive_fundamentals(db_session, ["AAPL"])
    db_session.add(_bar("AAPL", _TODAY + timedelta(days=1), "150"))
    await db_session.commit()

    await derive_fundamentals(db_session, ["AAPL"])

    payload = (await _snapshot(db_session)).json_payload
    assert payload["pe_ratio"] == pytest.approx(30.0)


async def test_derive_dividend_yield_sums_trailing_twelve_months(
    db_session: AsyncSession,
) -> None:
    """Yield = TTM dividends / price; payments older than a year are excluded."""
    await _seed_company(db_session)
    provider = StubDividends(
        {
            "AAPL": [
                {"date": (_TODAY - timedelta(days=400)).isoformat(), "amount": Decimal("9")},
                {"date": (_TODAY - timedelta(days=200)).isoformat(), "amount": Decimal("1.5")},
                {"date": (_TODAY - timedelta(days=20)).isoformat(), "amount": Decimal("0.5")},
            ]
        }
    )

    await derive_fundamentals(db_session, ["AAPL"], dividends_provider=provider)

    payload = (await _snapshot(db_session)).json_payload
    assert payload["dividend_yield"] == pytest.approx(0.02)


async def test_derive_dividend_yield_zero_when_no_dividends_paid(
    db_session: AsyncSession,
) -> None:
    """An empty dividend list means no dividend was paid: yield 0.0."""
    await _seed_company(db_session)

    await derive_fundamentals(db_session, ["AAPL"], dividends_provider=StubDividends({}))

    assert (await _snapshot(db_session)).json_payload["dividend_yield"] == 0.0


async def test_derive_dividend_provider_error_skips_field_not_ticker(
    db_session: AsyncSession,
) -> None:
    """A dividends provider failure drops the yield but keeps the other ratios."""
    await _seed_company(db_session)
    provider = StubDividends({"AAPL": RateLimitError("yahoo_chart: rate limited")})

    result = await derive_fundamentals(db_session, ["AAPL"], dividends_provider=provider)

    assert result.succeeded == ["AAPL"]
    payload = (await _snapshot(db_session)).json_payload
    assert "dividend_yield" not in payload
    assert payload["pe_ratio"] == pytest.approx(20.0)


async def test_derive_skips_ticker_without_price(db_session: AsyncSession) -> None:
    """No close → no snapshot; the ticker is recorded as failed with a reason."""
    db_session.add(Company(ticker="MSFT", name="Microsoft", currency="USD"))
    await db_session.commit()

    result = await derive_fundamentals(db_session, ["MSFT"])

    assert result.succeeded == []
    assert "price" in result.failed["MSFT"]
    rows = (await db_session.execute(select(FundamentalsSnapshot))).scalars().all()
    assert rows == []


async def test_derive_unknown_ticker_fails(db_session: AsyncSession) -> None:
    """Tickers without a company row are recorded as failed."""
    result = await derive_fundamentals(db_session, ["NOPE"])
    assert "NOPE" in result.failed


async def test_derive_ignores_non_finite_statement_values(db_session: AsyncSession) -> None:
    """Non-finite inputs never reach the snapshot (validated on derive)."""
    await _seed_company(db_session)
    statement = (
        await db_session.execute(
            select(Statement).where(Statement.period == "FY2026", Statement.stmt_type == "income")
        )
    ).scalar_one()
    statement.json_payload = {
        **statement.json_payload,
        "values": {"Revenues": float("inf"), "EarningsPerShareDiluted": 5.0},
    }
    await db_session.commit()

    await derive_fundamentals(db_session, ["AAPL"])

    payload = (await _snapshot(db_session)).json_payload
    assert "ps_ratio" not in payload
    assert payload["pe_ratio"] == pytest.approx(20.0)


async def test_derived_fundamentals_job_runs_for_active_companies(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job covers active companies only and uses the chart provider for dividends."""
    from app.universe import save_scope

    await save_scope(db_session, "full")
    await _seed_company(db_session, "AAPL")
    await _seed_company(db_session, "OLD")
    old = await db_session.get(Company, "OLD")
    assert old is not None
    old.active = False
    db_session.add(Company(ticker="MSFT", name="Microsoft", currency="USD"))
    await db_session.commit()
    stub = StubDividends({})
    monkeypatch.setattr(derived_fundamentals, "YahooChartProvider", lambda: stub)

    detail = await derived_fundamentals_job(db_session)

    assert detail["succeeded"] == 1
    assert detail["failed"] == 1
    assert sorted(stub.calls) == ["AAPL"]


async def _seed_custom(
    session: AsyncSession, ticker: str, rows: list[tuple[str, str, str, str, dict[str, Any]]]
) -> None:
    """Seed a company + price 100 with ``(source, period, end, stmt_type, values)`` rows."""
    session.add(Company(ticker=ticker, name=ticker, sector="Technology", currency="EUR"))
    session.add(_bar(ticker, _TODAY, "100"))
    for source, period, end, stmt_type, values in rows:
        row = _statement(ticker, period, end, stmt_type, values)
        row.source = source
        session.add(row)
    await session.commit()


async def test_derive_computes_pe_from_net_income_when_eps_is_missing(
    db_session: AsyncSession,
) -> None:
    """EU names lack reported EPS: P/E = price / (net income / shares)."""
    await _seed_custom(
        db_session,
        "SAP.DE",
        [
            ("yahoo", "FY2025", "2025-12-31", "income", {"NetIncomeLoss": 500.0}),
            ("yahoo", "FY2025", "2025-12-31", "balance", {"CommonStockSharesOutstanding": 100.0}),
        ],
    )

    await derive_fundamentals(db_session, ["SAP.DE"])

    payload = (await _snapshot(db_session, "SAP.DE")).json_payload
    assert payload["eps_ttm"] == pytest.approx(5.0)
    assert payload["pe_ratio"] == pytest.approx(20.0)


async def test_derive_loss_without_eps_has_no_pe(db_session: AsyncSession) -> None:
    await _seed_custom(
        db_session,
        "LOSS.DE",
        [
            ("yahoo", "FY2025", "2025-12-31", "income", {"NetIncomeLoss": -500.0}),
            ("yahoo", "FY2025", "2025-12-31", "balance", {"CommonStockSharesOutstanding": 100.0}),
        ],
    )

    await derive_fundamentals(db_session, ["LOSS.DE"])

    payload = (await _snapshot(db_session, "LOSS.DE")).json_payload
    assert payload["eps_ttm"] == pytest.approx(-5.0)
    assert "pe_ratio" not in payload


async def test_derive_uses_prior_year_shares_when_latest_period_lacks_them(
    db_session: AsyncSession,
) -> None:
    await _seed_custom(
        db_session,
        "GAP",
        [
            ("edgar", "FY2026", "2026-09-30", "income", {"EarningsPerShareDiluted": 5.0}),
            ("edgar", "FY2025", "2025-09-30", "balance", {"CommonStockSharesOutstanding": 100.0}),
        ],
    )

    await derive_fundamentals(db_session, ["GAP"])

    payload = (await _snapshot(db_session, "GAP")).json_payload
    assert payload["market_cap"] == pytest.approx(10_000.0)
    assert payload["pe_ratio"] == pytest.approx(20.0)


async def test_derive_does_not_carry_stale_eps_from_older_periods(
    db_session: AsyncSession,
) -> None:
    await _seed_custom(
        db_session,
        "STALE",
        [
            ("edgar", "FY2026", "2026-09-30", "balance", {"CommonStockSharesOutstanding": 100.0}),
            ("edgar", "FY2025", "2025-09-30", "income", {"EarningsPerShareDiluted": 5.0}),
        ],
    )

    await derive_fundamentals(db_session, ["STALE"])

    payload = (await _snapshot(db_session, "STALE")).json_payload
    assert "pe_ratio" not in payload
    assert payload["market_cap"] == pytest.approx(10_000.0)


async def test_derive_fills_gaps_from_secondary_source_for_same_year(
    db_session: AsyncSession,
) -> None:
    """EDGAR lacks shares; Yahoo has them for the same fiscal year."""
    await _seed_custom(
        db_session,
        "MIX",
        [
            ("edgar", "FY2025", "2025-12-31", "income", {"EarningsPerShareDiluted": 5.0}),
            ("yahoo", "FY2025", "2025-12-31", "balance", {"CommonStockSharesOutstanding": 100.0}),
        ],
    )

    await derive_fundamentals(db_session, ["MIX"])

    payload = (await _snapshot(db_session, "MIX")).json_payload
    assert payload["market_cap"] == pytest.approx(10_000.0)
    assert payload["pe_ratio"] == pytest.approx(20.0)


class StubQuotes:
    """Quote provider returning canned Yahoo quote dicts or raising."""

    name = "stub-quotes"

    def __init__(self, quotes: dict[str, dict[str, Any] | Exception]) -> None:
        self._quotes = quotes

    async def get_quote(self, ticker: str) -> dict[str, Any]:
        outcome = self._quotes[ticker]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


async def test_derive_fills_missing_multiples_from_the_quote(db_session: AsyncSession) -> None:
    """No statements at all: market cap, P/E and P/B come from the quote."""
    await _seed_custom(db_session, "NOSTMT", [])

    await derive_fundamentals(
        db_session,
        ["NOSTMT"],
        quotes_provider=StubQuotes(
            {
                "NOSTMT": {
                    "market_cap": 5_000.0,
                    "trailing_pe": 18.0,
                    "trailing_eps": 5.5,
                    "price_to_book": 3.0,
                    "book_value": 33.0,
                    "forward_pe": 16.0,
                }
            }
        ),
    )

    payload = (await _snapshot(db_session, "NOSTMT")).json_payload
    assert payload["market_cap"] == pytest.approx(5_000.0)
    assert payload["pe_ratio"] == pytest.approx(18.0)
    assert payload["eps_ttm"] == pytest.approx(5.5)
    assert payload["pb_ratio"] == pytest.approx(3.0)
    assert payload["book_value"] == pytest.approx(33.0)
    assert payload["forward_pe"] == pytest.approx(16.0)


async def test_derive_statement_values_win_over_the_quote(db_session: AsyncSession) -> None:
    await _seed_company(db_session)

    await derive_fundamentals(
        db_session,
        ["AAPL"],
        quotes_provider=StubQuotes({"AAPL": {"market_cap": 1.0, "trailing_pe": 99.0}}),
    )

    payload = (await _snapshot(db_session)).json_payload
    assert payload["pe_ratio"] == pytest.approx(20.0)
    assert payload["market_cap"] == pytest.approx(10_000.0)


async def test_derive_computes_price_to_sales_from_quote_market_cap(
    db_session: AsyncSession,
) -> None:
    await _seed_custom(
        db_session,
        "PS",
        [("edgar", "FY2025", "2025-12-31", "income", {"Revenues": 1_000.0})],
    )

    await derive_fundamentals(
        db_session, ["PS"], quotes_provider=StubQuotes({"PS": {"market_cap": 5_000.0}})
    )

    payload = (await _snapshot(db_session, "PS")).json_payload
    assert payload["ps_ratio"] == pytest.approx(5.0)


async def test_derive_survives_a_failing_quote(db_session: AsyncSession) -> None:
    await _seed_company(db_session)

    result = await derive_fundamentals(
        db_session, ["AAPL"], quotes_provider=StubQuotes({"AAPL": RateLimitError("429")})
    )

    assert result.succeeded == ["AAPL"]
    assert (await _snapshot(db_session)).json_payload["pe_ratio"] == pytest.approx(20.0)


async def test_derive_ignores_non_positive_quote_values(db_session: AsyncSession) -> None:
    await _seed_custom(db_session, "NEG", [])

    await derive_fundamentals(
        db_session,
        ["NEG"],
        quotes_provider=StubQuotes({"NEG": {"market_cap": -1.0, "trailing_pe": -4.0}}),
    )

    payload = (await _snapshot(db_session, "NEG")).json_payload
    assert "market_cap" not in payload
    assert "pe_ratio" not in payload


async def test_derived_fundamentals_job_covers_only_the_analysis_scope(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default scope is the core universe; non-index names are skipped nightly."""
    await _seed_company(db_session, "AAPL")
    aapl = await db_session.get(Company, "AAPL")
    assert aapl is not None
    aapl.is_sp500 = True
    await _seed_company(db_session, "MICRO")
    await db_session.commit()
    stub = StubDividends({})
    monkeypatch.setattr(derived_fundamentals, "YahooChartProvider", lambda: stub)

    await derived_fundamentals_job(db_session)

    assert stub.calls == ["AAPL"]
