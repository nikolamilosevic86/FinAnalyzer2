"""Fundamentals & statements sync tests (P1.2).

Covers untrusted-input validation on ingest (working agreement §2), the
EDGAR-bulk-over-API precedence rule, EU routing to yfinance statements,
and missing-field flagging (never silent drops — design §4.3).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from app.db.models import Company, FundamentalsSnapshot, Statement
from app.sync.fundamentals import (
    StatementSource,
    sync_fundamentals,
    sync_statements,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class StubFundamentalsProvider:
    """Provider returning canned fundamentals payloads."""

    name = "stub-fund"

    def __init__(self, payloads: dict[str, dict[str, Any] | Exception]) -> None:
        self._payloads = payloads

    async def get_fundamentals(self, ticker: str) -> dict[str, Any]:
        payload = self._payloads[ticker]
        if isinstance(payload, Exception):
            raise payload
        return payload


class StubStatementSource(StatementSource):
    """Statement source with canned rows and a precedence rank."""

    rank: int

    def __init__(
        self,
        name: str,
        rank: int,
        rows: dict[str, list[dict[str, Any]]],
    ) -> None:
        self.name = name
        self.rank = rank
        self._rows = rows

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        return self._rows.get(ticker, [])


def _statement_row(ticker: str = "AAPL", value: int = 1000) -> dict[str, Any]:
    return {
        "ticker": ticker,
        "concept": "Revenues",
        "period": "FY2024",
        "period_end": "2024-12-31",
        "stmt_type": "income",
        "value": value,
        "filed_at": "2025-02-01",
    }


async def _seed_companies(session: AsyncSession, tickers: list[str]) -> None:
    for ticker in tickers:
        session.add(Company(ticker=ticker, name=ticker, currency="USD"))
    await session.commit()


async def test_snapshot_schema_validated_on_ingest(
    db_session: AsyncSession,
) -> None:
    """A malformed fundamentals payload is rejected with a typed error."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubFundamentalsProvider(
        {"AAPL": {"ticker": "AAPL"}}  # missing required currency
    )
    result = await sync_fundamentals(db_session, provider, ["AAPL"])

    assert result.succeeded == []
    assert "AAPL" in result.failed
    assert "currency" in result.failed["AAPL"]
    count = await db_session.scalar(select(func.count()).select_from(FundamentalsSnapshot))
    assert count == 0


async def test_snapshot_valid_payload_persisted(db_session: AsyncSession) -> None:
    """A valid payload lands as a snapshot row with today's as_of."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubFundamentalsProvider(
        {"AAPL": {"ticker": "AAPL", "currency": "USD", "pe_ratio": 38.2}}
    )
    result = await sync_fundamentals(db_session, provider, ["AAPL"])

    assert result.succeeded == ["AAPL"]
    row = (await db_session.execute(select(FundamentalsSnapshot))).scalars().one()
    assert row.ticker == "AAPL"
    assert row.as_of == date.today()
    assert row.json_payload["pe_ratio"] == 38.2
    assert row.source == "stub-fund"


async def test_snapshot_rejects_wrong_types(db_session: AsyncSession) -> None:
    """Non-numeric pe_ratio is rejected (untrusted provider input)."""
    await _seed_companies(db_session, ["AAPL"])
    provider = StubFundamentalsProvider(
        {"AAPL": {"ticker": "AAPL", "currency": "USD", "pe_ratio": "expensive"}}
    )
    result = await sync_fundamentals(db_session, provider, ["AAPL"])
    assert result.succeeded == []
    assert "AAPL" in result.failed


async def test_statements_edgar_bulk_wins_over_api(db_session: AsyncSession) -> None:
    """When both sources have rows, the lower-rank (bulk) source wins."""
    await _seed_companies(db_session, ["AAPL"])
    bulk = StubStatementSource("edgar-bulk", rank=0, rows={"AAPL": [_statement_row(value=111)]})
    api = StubStatementSource("edgar-api", rank=1, rows={"AAPL": [_statement_row(value=222)]})

    result = await sync_statements(db_session, [api, bulk], ["AAPL"])
    assert result.succeeded == ["AAPL"]

    row = (await db_session.execute(select(Statement))).scalars().one()
    assert row.json_payload["value"] == 111
    assert row.source == "edgar-bulk"


async def test_european_tickers_route_to_yfinance_statements(
    db_session: AsyncSession,
) -> None:
    """EU names (no EDGAR coverage) fall back to the yfinance source."""
    db_session.add(Company(ticker="ASML", name="ASML", currency="EUR"))
    await db_session.commit()
    edgar = StubStatementSource("edgar-bulk", rank=0, rows={})
    yf = StubStatementSource("yfinance", rank=1, rows={"ASML": [_statement_row("ASML", value=77)]})

    result = await sync_statements(db_session, [edgar, yf], ["ASML"])
    assert result.succeeded == ["ASML"]

    row = (await db_session.execute(select(Statement))).scalars().one()
    assert row.source == "yfinance"
    assert row.json_payload["value"] == 77


async def test_missing_fields_flagged_not_dropped(db_session: AsyncSession) -> None:
    """A statement row with a None optional field is stored with flags."""
    await _seed_companies(db_session, ["AAPL"])
    sparse = _statement_row()
    sparse["filed_at"] = None  # present in the source schema, but absent
    source = StubStatementSource("edgar-bulk", rank=0, rows={"AAPL": [sparse]})

    result = await sync_statements(db_session, [source], ["AAPL"])
    assert result.succeeded == ["AAPL"]

    row = (await db_session.execute(select(Statement))).scalars().one()
    assert row.filed_at is None
    assert row.json_payload["_missing_fields"] == ["filed_at"]


async def test_statement_sync_is_idempotent(db_session: AsyncSession) -> None:
    """Re-running the statement sync does not duplicate rows."""
    await _seed_companies(db_session, ["AAPL"])
    source = StubStatementSource("edgar-bulk", rank=0, rows={"AAPL": [_statement_row()]})
    await sync_statements(db_session, [source], ["AAPL"])
    await sync_statements(db_session, [source], ["AAPL"])

    count = await db_session.scalar(select(func.count()).select_from(Statement))
    assert count == 1


def test_statement_row_requires_core_fields() -> None:
    """A row missing core fields raises a typed validation error."""
    from app.sync.fundamentals import StatementValidationError

    with pytest.raises(StatementValidationError):
        _ = {"period": "FY2024"}  # placeholder; real assert below
        validate_statement_row({"period": "FY2024"})


def validate_statement_row(row: dict[str, Any]) -> None:
    """Local helper mirroring the sync's core-field validation."""
    from app.sync.fundamentals import _validate_statement_row

    _validate_statement_row(row)


def _aggregated_row(values: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": "AAPL",
        "period": "FY2024",
        "period_end": "2024-09-28",
        "stmt_type": "income",
        "values": values,
        "filed_at": "2024-11-01",
        "form": "10-K",
        "fy": 2024,
        "fp": "FY",
    }


async def test_aggregated_values_row_is_persisted(db_session: AsyncSession) -> None:
    """A row with a ``values`` concept map (EDGAR annual shape) syncs.

    Regression: rows without a scalar ``value`` raised an uncaught
    StatementValidationError and crashed the nightly job.
    """
    await _seed_companies(db_session, ["AAPL"])
    row = _aggregated_row({"Revenues": 391035000000, "NetIncomeLoss": 93736000000})
    source = StubStatementSource("edgar", rank=0, rows={"AAPL": [row]})

    result = await sync_statements(db_session, [source], ["AAPL"])

    assert result.succeeded == ["AAPL"]
    stored = (await db_session.execute(select(Statement))).scalars().one()
    assert stored.period == "FY2024"
    assert stored.stmt_type == "income"
    assert stored.json_payload["values"] == {
        "Revenues": 391035000000,
        "NetIncomeLoss": 93736000000,
    }


async def test_non_numeric_values_entries_dropped(db_session: AsyncSession) -> None:
    """Non-numeric concept values (untrusted input) are dropped on ingest."""
    await _seed_companies(db_session, ["AAPL"])
    row = _aggregated_row({"Revenues": 1000, "GrossProfit": "n/a", "NetIncomeLoss": True})
    source = StubStatementSource("edgar", rank=0, rows={"AAPL": [row]})

    await sync_statements(db_session, [source], ["AAPL"])

    stored = (await db_session.execute(select(Statement))).scalars().one()
    assert stored.json_payload["values"] == {"Revenues": 1000}


@pytest.mark.parametrize(
    "values",
    [{}, {"Revenues": "n/a"}, None],
)
def test_row_without_value_or_numeric_values_rejected(values: Any) -> None:
    """A row needs a scalar value or a non-empty numeric values map."""
    from app.sync.fundamentals import StatementValidationError

    row = _aggregated_row({})
    row["values"] = values
    with pytest.raises(StatementValidationError):
        validate_statement_row(row)


@pytest.mark.parametrize("missing", ["ticker", "period", "period_end", "stmt_type"])
def test_values_row_missing_core_field_rejected(missing: str) -> None:
    """Rows with a values map still need ticker/period/period_end/stmt_type."""
    from app.sync.fundamentals import StatementValidationError

    row = _aggregated_row({"Revenues": 1})
    del row[missing]
    with pytest.raises(StatementValidationError):
        validate_statement_row(row)


async def test_invalid_row_fails_ticker_without_crashing_sync(
    db_session: AsyncSession,
) -> None:
    """A malformed row fails only its ticker; other tickers still sync."""
    await _seed_companies(db_session, ["AAPL", "MSFT"])
    bad = _aggregated_row({})
    good = _aggregated_row({"Revenues": 5}) | {"ticker": "MSFT"}
    source = StubStatementSource("edgar", rank=0, rows={"AAPL": [bad], "MSFT": [good]})

    result = await sync_statements(db_session, [source], ["AAPL", "MSFT"])

    assert result.succeeded == ["MSFT"]
    assert "AAPL" in result.failed
