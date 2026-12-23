"""Fundamentals & statements sync (P1.2, design §5.3 job 3).

- **Fundamentals snapshots** (daily, chunked): yfinance quote-level data,
  validated on ingest — provider payloads are untrusted input (working
  agreement §2); malformed payloads are rejected with typed errors.
- **Statements**: nightly EDGAR bulk parse (US) with yfinance fallback for
  European names (§5.1.5). When several sources cover a ticker, the lower
  rank wins (EDGAR bulk = 0 is authoritative for US names).

Missing optional fields are **flagged, never silently dropped** (§4.3):
the stored payload carries a ``_missing_fields`` list.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company, FundamentalsSnapshot, Statement
from app.ingestion.base import NoDataError, ProviderError

# Required fields for a fundamentals snapshot payload.
_REQUIRED_FUNDAMENTAL_FIELDS = ("ticker", "currency")
# Numeric fields, when present, must be numbers (untrusted input).
_NUMERIC_FIELDS = (
    "pe_ratio",
    "forward_pe",
    "pb_ratio",
    "ps_ratio",
    "eps_ttm",
    "dividend_yield",
    "beta",
    "market_cap",
    "book_value",
)
# Core fields a statement row must carry, plus either a scalar ``value`` or
# a non-empty ``values`` concept map (EDGAR annual rows).
_REQUIRED_STATEMENT_FIELDS = ("ticker", "period", "period_end", "stmt_type")
_SCALAR_VALUE_FIELD = "value"
_VALUES_FIELD = "values"
# Optional statement fields flagged when absent.
_OPTIONAL_STATEMENT_FIELDS = ("filed_at", "period_start", "form", "fy", "fp")


class FundamentalsValidationError(ProviderError):
    """A fundamentals payload failed schema validation on ingest."""


class StatementValidationError(ProviderError):
    """A statement row failed core-field validation."""


class FundamentalsProvider(Protocol):
    """Provider exposing ``get_fundamentals``."""

    name: str

    async def get_fundamentals(self, ticker: str) -> dict[str, Any]:
        """Return the quote-level fundamentals snapshot for ``ticker``."""
        ...


class StatementSource(Protocol):
    """A source of statement rows with a precedence rank."""

    name: str
    rank: int

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        """Return statement rows for ``ticker``."""
        ...


@dataclass
class SyncResult:
    """Outcome of one sync run."""

    succeeded: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


def _validate_fundamentals(ticker: str, payload: dict[str, Any]) -> None:
    """Validate an untrusted fundamentals payload; raise on violation.

    Args:
        ticker: The ticker the payload claims to describe.
        payload: The provider payload.

    Raises:
        FundamentalsValidationError: Missing required fields, ticker
            mismatch, or a non-numeric value in a numeric field.
    """
    for required in _REQUIRED_FUNDAMENTAL_FIELDS:
        if required not in payload or payload[required] in (None, ""):
            raise FundamentalsValidationError(
                f"fundamentals payload for {ticker} missing required field: {required}"
            )
    if str(payload["ticker"]).upper() != ticker.upper():
        raise FundamentalsValidationError(
            f"fundamentals payload ticker mismatch: {payload['ticker']} != {ticker}"
        )
    for numeric in _NUMERIC_FIELDS:
        if numeric in payload and not isinstance(payload[numeric], int | float):
            raise FundamentalsValidationError(
                f"fundamentals payload for {ticker}: {numeric} must be numeric, "
                f"got {type(payload[numeric]).__name__}"
            )


async def sync_fundamentals(
    session: AsyncSession,
    provider: FundamentalsProvider,
    tickers: list[str],
) -> SyncResult:
    """Sync fundamentals snapshots for ``tickers`` (one per ticker, today).

    Args:
        session: Active async database session.
        provider: Fundamentals provider (usually a ProviderChain).
        tickers: Tickers to sync.

    Returns:
        A :class:`SyncResult`; failures carry the validation reason.
    """
    known = set((await session.execute(select(Company.ticker))).scalars().all())
    result = SyncResult()
    today = date.today()
    for ticker in tickers:
        if ticker not in known:
            result.failed[ticker] = "unknown ticker (no company row)"
            continue
        try:
            payload = await provider.get_fundamentals(ticker)
            _validate_fundamentals(ticker, payload)
        except NoDataError as exc:
            result.failed[ticker] = f"no data: {exc}"
            continue
        except ProviderError as exc:
            result.failed[ticker] = f"provider error: {exc}"
            continue

        existing = (
            await session.execute(
                select(FundamentalsSnapshot).where(
                    FundamentalsSnapshot.ticker == ticker,
                    FundamentalsSnapshot.as_of == today,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                FundamentalsSnapshot(
                    ticker=ticker,
                    as_of=today,
                    json_payload=payload,
                    source=provider.name,
                )
            )
        else:
            existing.json_payload = payload
            existing.source = provider.name
        result.succeeded.append(ticker)
    await session.commit()
    return result


def _is_number(value: Any) -> bool:
    """Whether ``value`` is a real number (bools are not amounts)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _numeric_values(values: Any) -> dict[str, int | float]:
    """Keep only numeric entries of an untrusted ``values`` concept map."""
    if not isinstance(values, dict):
        return {}
    return {str(concept): amount for concept, amount in values.items() if _is_number(amount)}


def _validate_statement_row(row: dict[str, Any]) -> None:
    """Validate core statement fields; raise on violation.

    A row must carry ticker, period, period_end and stmt_type, and either a
    scalar ``value`` or a ``values`` map with at least one numeric entry.

    Raises:
        StatementValidationError: A core field or every value is missing.
    """
    for required in _REQUIRED_STATEMENT_FIELDS:
        if required not in row or row[required] in (None, ""):
            raise StatementValidationError(f"statement row missing required field: {required}")
    has_scalar = row.get(_SCALAR_VALUE_FIELD) not in (None, "")
    if not has_scalar and not _numeric_values(row.get(_VALUES_FIELD)):
        raise StatementValidationError(
            "statement row missing required field: value (or numeric values)"
        )


def _flag_missing(row: dict[str, Any]) -> dict[str, Any]:
    """Return the payload with absent optional fields flagged (§4.3).

    Only fields the row's source schema actually carries (i.e. keys the
    source ever populates) are flagged — a field the source never provides
    is not "missing", it is out of scope for that source.
    """
    payload = dict(row)
    if _VALUES_FIELD in payload:
        payload[_VALUES_FIELD] = _numeric_values(payload[_VALUES_FIELD])
    missing = [
        name for name in _OPTIONAL_STATEMENT_FIELDS if name in row and payload.get(name) is None
    ]
    payload["_missing_fields"] = missing
    return payload


async def sync_statements(
    session: AsyncSession,
    sources: list[StatementSource],
    tickers: list[str],
) -> SyncResult:
    """Sync statements for ``tickers`` from the best available source.

    Sources are tried in rank order (lower rank = higher precedence); the
    first source returning rows wins. EDGAR bulk (rank 0) therefore beats
    the per-ticker API, and European names fall through to yfinance.

    Args:
        session: Active async database session.
        sources: Statement sources sorted by ascending rank.
        tickers: Tickers to sync.

    Returns:
        A :class:`SyncResult` with per-ticker outcomes; a ticker whose rows
        fail validation is recorded as failed (never aborts the run).
    """
    known = set((await session.execute(select(Company.ticker))).scalars().all())
    ordered = sorted(sources, key=lambda source: source.rank)
    result = SyncResult()
    for ticker in tickers:
        if ticker not in known:
            result.failed[ticker] = "unknown ticker (no company row)"
            continue
        rows: list[dict[str, Any]] | None = None
        chosen: StatementSource | None = None
        last_error = ""
        for source in ordered:
            try:
                candidate = await source.get_statements(ticker)
            except (NoDataError, ProviderError) as exc:
                last_error = f"{source.name}: {exc}"
                continue
            if candidate:
                rows = candidate
                chosen = source
                break
        if rows is None or chosen is None:
            result.failed[ticker] = last_error or "no source returned statements"
            continue

        # Validate the whole batch first: one malformed row fails the ticker
        # (recorded, not raised) without writing a partial statement set.
        try:
            for row in rows:
                _validate_statement_row(row)
        except StatementValidationError as exc:
            result.failed[ticker] = f"{chosen.name}: {exc}"
            continue

        for row in rows:
            payload = _flag_missing(row)
            period = str(row["period"])
            stmt_type = str(row["stmt_type"])
            filed_at = row.get("filed_at")
            filed_dt = datetime.fromisoformat(str(filed_at)) if filed_at is not None else None
            existing = (
                await session.execute(
                    select(Statement).where(
                        Statement.ticker == ticker,
                        Statement.period == period,
                        Statement.stmt_type == stmt_type,
                        Statement.source == chosen.name,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    Statement(
                        ticker=ticker,
                        period=period,
                        period_end=date.fromisoformat(str(row["period_end"])),
                        stmt_type=stmt_type,
                        json_payload=payload,
                        source=chosen.name,
                        filed_at=filed_dt,
                    )
                )
            else:
                existing.json_payload = payload
                existing.filed_at = filed_dt
        result.succeeded.append(ticker)
    await session.commit()
    return result
