"""Per-domain syncs (P1.4): analysts, executives, calendar, FX, bond yields.

Each sync validates untrusted provider payloads (typed errors), upserts
idempotently, and isolates per-ticker failures. Bond yields feed the
Graham baseline (§6.6); FX rates feed base-currency conversion (§5.1.5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import AnalystData, BondYield, Company, EarningsCalendar, Executive, FxRate
from app.ingestion.base import NoDataError, ProviderError

logger = get_logger(__name__)


class DomainValidationError(ProviderError):
    """A provider payload failed domain validation on ingest."""


@dataclass
class SyncResult:
    """Outcome of one domain-sync run."""

    succeeded: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


class AnalystProvider(Protocol):
    """Provider exposing ``get_analyst_data``."""

    name: str

    async def get_analyst_data(self, ticker: str) -> dict[str, Any]:
        """Return analyst consensus/distribution for ``ticker``."""
        ...


class OfficerProvider(Protocol):
    """Provider exposing ``get_officers``."""

    name: str

    async def get_officers(self, ticker: str) -> list[dict[str, Any]]:
        """Return company officers for ``ticker``."""
        ...


class CalendarProvider(Protocol):
    """Provider exposing ``get_calendar``."""

    name: str

    async def get_calendar(self, ticker: str) -> dict[str, Any]:
        """Return the earnings event for ``ticker``."""
        ...


class FxProvider(Protocol):
    """Provider exposing ``get_fx_rates``."""

    name: str

    async def get_fx_rates(self, pairs: list[str]) -> dict[str, Decimal]:
        """Return daily FX rates for the requested pairs."""
        ...


class BondProvider(Protocol):
    """Provider exposing ``get_bond_yields``."""

    name: str

    async def get_bond_yields(self, series: str) -> list[dict[str, Any]]:
        """Return observations for a bond-yield series."""
        ...


async def _known_tickers(session: AsyncSession) -> set[str]:
    """The set of tickers with a company row."""
    return set((await session.execute(select(Company.ticker))).scalars().all())


def _validate_distribution(ticker: str, payload: dict[str, Any]) -> None:
    """Validate an analyst payload; raise on violation."""
    distribution = payload.get("distribution")
    if not isinstance(distribution, dict):
        raise DomainValidationError(f"analyst payload for {ticker} missing distribution")
    for key, value in distribution.items():
        if not isinstance(value, int | float):
            raise DomainValidationError(f"analyst distribution for {ticker}: {key} must be numeric")


# Mean rating (5 = strong buy … 1 = strong sell) → label, using rounded half-points.
_CONSENSUS_LABELS: tuple[tuple[float, str], ...] = (
    (4.5, "strong_buy"),
    (3.5, "buy"),
    (2.5, "hold"),
    (1.5, "sell"),
)


def consensus_label(distribution: Any) -> str | None:
    """The consensus label implied by a rating distribution (None without ratings).

    Uses the same 1–5 points as the Analysts pillar (``consensus_from_distribution``).
    """
    if not isinstance(distribution, dict):
        return None
    from app.scoring.pipeline import consensus_from_distribution

    mean = consensus_from_distribution(
        {k: int(v) for k, v in distribution.items() if isinstance(v, int)}
    )
    if mean is None:
        return None
    return next((label for floor, label in _CONSENSUS_LABELS if mean >= floor), "strong_sell")


async def sync_analyst_data(
    session: AsyncSession,
    provider: AnalystProvider,
    tickers: list[str],
) -> SyncResult:
    """Upsert analyst consensus snapshots (one row per ticker/day).

    Args:
        session: Active async database session.
        provider: Analyst provider (usually a ProviderChain).
        tickers: Tickers to sync.

    Returns:
        A :class:`SyncResult` with per-ticker outcomes.
    """
    known = await _known_tickers(session)
    result = SyncResult()
    today = date.today()
    for ticker in tickers:
        if ticker not in known:
            result.failed[ticker] = "unknown ticker (no company row)"
            continue
        try:
            payload = await provider.get_analyst_data(ticker)
            _validate_distribution(ticker, payload)
        except NoDataError as exc:
            result.failed[ticker] = f"no data: {exc}"
            continue
        except ProviderError as exc:
            result.failed[ticker] = f"provider error: {exc}"
            continue

        existing = (
            await session.execute(
                select(AnalystData).where(AnalystData.ticker == ticker, AnalystData.as_of == today)
            )
        ).scalar_one_or_none()
        mean_target = payload.get("mean_target")
        row = existing or AnalystData(ticker=ticker, as_of=today, source=provider.name)
        row.distribution_json = payload.get("distribution")
        row.consensus = payload.get("consensus") or consensus_label(payload.get("distribution"))
        row.mean_target = Decimal(str(mean_target)) if mean_target is not None else None
        row.analyst_count = payload.get("analyst_count")
        row.source = provider.name
        if existing is None:
            session.add(row)
        result.succeeded.append(ticker)
    await session.commit()
    return result


async def sync_executives(
    session: AsyncSession,
    provider: OfficerProvider,
    tickers: list[str],
) -> SyncResult:
    """Replace each ticker's officer set with the provider's list.

    Args:
        session: Active async database session.
        provider: Officer provider (usually a ProviderChain).
        tickers: Tickers to sync.

    Returns:
        A :class:`SyncResult` with per-ticker outcomes.
    """
    known = await _known_tickers(session)
    result = SyncResult()
    for ticker in tickers:
        if ticker not in known:
            result.failed[ticker] = "unknown ticker (no company row)"
            continue
        try:
            officers = await provider.get_officers(ticker)
        except NoDataError as exc:
            result.failed[ticker] = f"no data: {exc}"
            continue
        except ProviderError as exc:
            result.failed[ticker] = f"provider error: {exc}"
            continue

        await session.execute(delete(Executive).where(Executive.ticker == ticker))
        for officer in officers:
            session.add(
                Executive(
                    ticker=ticker,
                    name=str(officer["name"]),
                    title=officer.get("title"),
                    age=officer.get("age"),
                    since=officer.get("since"),
                )
            )
        result.succeeded.append(ticker)
    await session.commit()
    return result


def _validate_calendar(ticker: str, payload: dict[str, Any]) -> None:
    """Validate an earnings-calendar payload; raise on violation."""
    if not payload.get("earnings_date"):
        raise DomainValidationError(f"calendar payload for {ticker} missing earnings_date")


async def sync_calendar(
    session: AsyncSession,
    provider: CalendarProvider,
    tickers: list[str],
) -> SyncResult:
    """Upsert earnings-calendar events (one per ticker/earnings_date).

    Args:
        session: Active async database session.
        provider: Calendar provider (usually a ProviderChain).
        tickers: Tickers to sync.

    Returns:
        A :class:`SyncResult` with per-ticker outcomes.
    """
    known = await _known_tickers(session)
    result = SyncResult()
    for ticker in tickers:
        if ticker not in known:
            result.failed[ticker] = "unknown ticker (no company row)"
            continue
        try:
            payload = await provider.get_calendar(ticker)
            _validate_calendar(ticker, payload)
        except NoDataError as exc:
            result.failed[ticker] = f"no data: {exc}"
            continue
        except ProviderError as exc:
            result.failed[ticker] = f"provider error: {exc}"
            continue

        try:
            earnings_date = date.fromisoformat(str(payload["earnings_date"]))
        except ValueError as exc:
            result.failed[ticker] = f"unparseable earnings_date: {payload['earnings_date']!r}"
            logger.debug("calendar_date_parse_failed", ticker=ticker, error=str(exc))
            continue
        existing = (
            await session.execute(
                select(EarningsCalendar).where(
                    EarningsCalendar.ticker == ticker,
                    EarningsCalendar.earnings_date == earnings_date,
                )
            )
        ).scalar_one_or_none()
        eps = payload.get("eps_estimate")
        revenue = payload.get("revenue_estimate")
        row = existing or EarningsCalendar(ticker=ticker, earnings_date=earnings_date)
        row.eps_estimate = Decimal(str(eps)) if eps is not None else None
        row.revenue_estimate = Decimal(str(revenue)) if revenue is not None else None
        row.hour = payload.get("hour")
        if existing is None:
            session.add(row)
        result.succeeded.append(ticker)
    await session.commit()
    return result


async def sync_fx_rates(
    session: AsyncSession,
    provider: FxProvider,
    pairs: list[str],
) -> SyncResult:
    """Upsert today's FX rates per pair (idempotent per pair/date).

    Args:
        session: Active async database session.
        provider: FX provider (usually a ProviderChain).
        pairs: Currency pairs (e.g. ``["EURUSD"]``).

    Returns:
        A :class:`SyncResult` keyed by pair.
    """
    result = SyncResult()
    today = date.today()
    try:
        rates = await provider.get_fx_rates(pairs)
    except (NoDataError, ProviderError) as exc:
        result.failed = dict.fromkeys(pairs, f"provider error: {exc}")
        return result

    for pair in pairs:
        rate = rates.get(pair)
        if rate is None:
            result.failed[pair] = "no rate returned"
            continue
        existing = (
            await session.execute(select(FxRate).where(FxRate.pair == pair, FxRate.date == today))
        ).scalar_one_or_none()
        if existing is None:
            session.add(FxRate(pair=pair, date=today, rate=Decimal(str(rate))))
        else:
            existing.rate = Decimal(str(rate))
        result.succeeded.append(pair)
    await session.commit()
    return result


def _parse_yield(value: Any) -> Decimal:
    """Parse a bond-yield observation to Decimal; raise on garbage."""
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise DomainValidationError(f"bond yield value not numeric: {value!r}") from exc
    if not number.is_finite():
        raise DomainValidationError(f"bond yield value not finite: {value!r}")
    return number


async def sync_bond_yields(
    session: AsyncSession,
    provider: BondProvider,
    series: str,
) -> SyncResult:
    """Upsert observations for a bond-yield series (e.g. FRED ``AAA``).

    Args:
        session: Active async database session.
        provider: Bond-yield provider (usually a ProviderChain).
        series: The series code (``AAA`` for the Graham baseline, §6.6).

    Returns:
        A :class:`SyncResult` keyed by series name.
    """
    result = SyncResult()
    try:
        observations = await provider.get_bond_yields(series)
    except (NoDataError, ProviderError) as exc:
        result.failed[series] = f"provider error: {exc}"
        return result

    for obs in observations:
        # Untrusted provider rows: one malformed observation is skipped, not fatal.
        try:
            day = date.fromisoformat(str(obs["date"]))
            value = _parse_yield(obs["value"])
        except (KeyError, TypeError, ValueError, DomainValidationError) as exc:
            logger.warning("bond_yield_row_skipped", series=series, error=str(exc))
            continue
        existing = (
            await session.execute(
                select(BondYield).where(BondYield.series == series, BondYield.date == day)
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(BondYield(series=series, date=day, value=value))
        else:
            existing.value = value
    result.succeeded.append(series)
    await session.commit()
    return result
