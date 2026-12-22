"""Freshness & staleness service (P1.6, design §4.2).

Per-domain staleness thresholds drive the UI freshness banner and
``/admin/health``:

- prices: 1 trading day (approximated as 1 calendar day; weekends make
  Monday-morning prices ~3 days old — the banner copy says "trading day")
- news: 24 h
- analysts / fundamentals: 7 days
- statements: 100 days (quarterly filing cycle)

Levels: ``ok`` (within threshold), ``amber`` (within 2×), ``red``
(beyond 2× or no data at all). Missing data is always red — never
silently rendered as fresh (design principle 4: staleness is flagged,
never hidden).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

# Design §4.2 staleness thresholds per domain.
STALENESS_THRESHOLDS: dict[str, timedelta] = {
    "prices": timedelta(days=1),
    "news": timedelta(hours=24),
    "analysts": timedelta(days=7),
    "fundamentals": timedelta(days=7),
    "statements": timedelta(days=100),
}

# Fallback for domains without an explicit threshold.
_DEFAULT_THRESHOLD = timedelta(days=7)


@dataclass(frozen=True)
class DomainFreshness:
    """Freshness state of one data domain."""

    domain: str
    level: str  # "ok" | "amber" | "red"
    as_of: datetime | None
    age_hours: float | None


def staleness_level(domain: str, as_of: datetime | None) -> str:
    """Classify one domain's staleness level.

    Args:
        domain: The data domain (key into ``STALENESS_THRESHOLDS``).
        as_of: When the data was last updated (None = no data).

    Returns:
        ``"ok"``, ``"amber"``, or ``"red"``.
    """
    if as_of is None:
        return "red"
    threshold = STALENESS_THRESHOLDS.get(domain, _DEFAULT_THRESHOLD)
    aware = as_of if as_of.tzinfo is not None else as_of.replace(tzinfo=UTC)
    age = datetime.now(tz=UTC) - aware
    if age <= threshold:
        return "ok"
    if age <= threshold * 2:
        return "amber"
    return "red"


def freshness_for_domain(domain: str, as_of: datetime | None) -> DomainFreshness:
    """Build the freshness payload for one domain.

    Args:
        domain: The data domain.
        as_of: When the data was last updated (None = no data).

    Returns:
        A :class:`DomainFreshness` with level, as_of, and age in hours.
    """
    level = staleness_level(domain, as_of)
    if as_of is None:
        return DomainFreshness(domain=domain, level=level, as_of=None, age_hours=None)
    aware = as_of if as_of.tzinfo is not None else as_of.replace(tzinfo=UTC)
    age_hours = (datetime.now(tz=UTC) - aware).total_seconds() / 3600
    return DomainFreshness(domain=domain, level=level, as_of=aware, age_hours=round(age_hours, 1))


# Latest-timestamp query per domain (max over the domain's table).
async def _latest_as_of(session: AsyncSession, domain: str) -> datetime | None:
    """Return the latest timestamp for ``domain`` across the universe."""
    from app.db.models import (
        AnalystData,
        FundamentalsSnapshot,
        NewsItem,
        PriceDaily,
        Statement,
    )

    value: Any = None
    if domain == "prices":
        value = await session.scalar(select(func.max(PriceDaily.date)))
    elif domain == "news":
        value = await session.scalar(select(func.max(NewsItem.published_at)))
    elif domain == "analysts":
        value = await session.scalar(select(func.max(AnalystData.as_of)))
    elif domain == "fundamentals":
        value = await session.scalar(select(func.max(FundamentalsSnapshot.as_of)))
    elif domain == "statements":
        value = await session.scalar(select(func.max(Statement.filed_at)))
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time(), tzinfo=UTC)
    return None


async def freshness_map(
    session: AsyncSession, tickers: list[str] | None = None
) -> list[DomainFreshness]:
    """Compute the per-domain freshness map for the UI banner + health.

    Args:
        session: Active async database session.
        tickers: Optional ticker scope (v1 freshness is universe-wide; the
            argument is accepted for API symmetry and future per-ticker
            staleness).

    Returns:
        One :class:`DomainFreshness` per tracked domain.
    """
    domains = ("prices", "news", "analysts", "fundamentals", "statements")
    result: list[DomainFreshness] = []
    for domain in domains:
        raw = await _latest_as_of(session, domain)
        as_of: datetime | None = None
        if raw is not None:
            # Date columns come back as `date`, timestamps may be naive;
            # normalize both to aware UTC datetimes for age math.
            as_of = (
                datetime.combine(raw, datetime.min.time(), tzinfo=UTC)
                if not isinstance(raw, datetime)
                else (raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC))
            )
        result.append(freshness_for_domain(domain, as_of))
    return result
