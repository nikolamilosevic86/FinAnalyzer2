"""Job callables wiring the sync services to the scheduler (P1.5).

Each job is an async callable taking a session and returning a detail
dict for the ``refresh_log`` audit row. Provider chains are built lazily
inside the jobs so importing this module never requires credentials.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company
from app.ingestion.chain import ProviderChain
from app.ingestion.contract import ContractSuite
from app.ingestion.edgar import EdgarProvider
from app.ingestion.finnhub import FinnhubProvider
from app.ingestion.yahoo_chart import YahooChartProvider
from app.ingestion.yahoo_news import YahooNewsProvider
from app.ingestion.yahoo_quote import YahooQuoteProvider
from app.ingestion.yahoo_statements import YahooStatementsProvider
from app.ingestion.yfinance import YFinanceProvider
from app.seeds.universe import seed_universe
from app.sync.domains import (
    sync_analyst_data,
    sync_bond_yields,
    sync_calendar,
    sync_fx_rates,
)
from app.sync.fundamentals import StatementSource, sync_fundamentals, sync_statements
from app.sync.news import sync_news
from app.sync.prices import sync_prices
from app.universe import load_scope, scope_tickers

_BASE_FX_PAIRS = ["EURUSD", "GBPUSD", "CHFUSD", "SEKUSD"]


def _finnhub() -> FinnhubProvider | None:
    """The Finnhub provider if a token is configured, else None."""
    key = os.environ.get("FINNHUB_API_KEY", "")
    return FinnhubProvider(api_key=key) if key else None


def _price_chain() -> ProviderChain:
    """The price-domain chain: Yahoo chart API first, yfinance fallback.

    The chart endpoint needs no cookie/crumb and tolerates concurrent calls,
    while yfinance's session handshake is frequently rate-limited and capped
    at ~1.5 calls/s — so the fast endpoint leads and yfinance backs it up
    (never single-sourced).
    """
    return ProviderChain([YahooChartProvider(), YFinanceProvider()])


def _news_chain() -> ProviderChain:
    """The news chain: Finnhub first (when keyed), Yahoo search/RSS, then yfinance."""
    providers: list[Any] = []
    finnhub = _finnhub()
    if finnhub is not None:
        providers.append(finnhub)
    providers.append(YahooNewsProvider())
    providers.append(YFinanceProvider())
    return ProviderChain(providers)


def _analyst_chain() -> ProviderChain:
    """The analyst chain: Finnhub (keyed), keyless Yahoo quoteSummary, then yfinance."""
    providers: list[Any] = []
    finnhub = _finnhub()
    if finnhub is not None:
        providers.append(finnhub)
    providers.append(YahooQuoteProvider())
    providers.append(YFinanceProvider())
    return ProviderChain(providers)


async def _active_tickers(session: AsyncSession) -> list[str]:
    """Tickers of the user's analysis scope (core index members unless set to full)."""
    return await scope_tickers(session, await load_scope(session))


async def _eu_tickers(session: AsyncSession) -> set[str]:
    """Tickers on the European paths (§5.1.5)."""
    rows = (
        await session.execute(
            select(Company.ticker).where(
                Company.active.is_(True),
                (Company.is_eurostoxx50.is_(True)) | (Company.is_dax.is_(True)),
            )
        )
    ).scalars()
    return set(rows)


async def universe_refresh_job(session: AsyncSession) -> dict[str, Any]:
    """Weekly universe rebuild (EDGAR + European constituent lists)."""
    count = await seed_universe(session)
    return {"active_companies": count}


async def price_sync_job(session: AsyncSession) -> dict[str, Any]:
    """Daily post-close price sync + derived indicators."""
    tickers = await _active_tickers(session)
    result = await sync_prices(session, _price_chain(), tickers)
    return {
        "succeeded": len(result.succeeded),
        "failed": len(result.failed),
        "rows": result.rows_upserted,
    }


async def fundamentals_sync_job(session: AsyncSession) -> dict[str, Any]:
    """Daily chunked fundamentals snapshot sync."""
    tickers = await _active_tickers(session)
    result = await sync_fundamentals(session, _price_chain(), tickers)
    return {"succeeded": len(result.succeeded), "failed": len(result.failed)}


def _statement_sources() -> list[StatementSource]:
    """EDGAR first, then Yahoo fundamentals-timeseries (Europe and EDGAR gaps).

    yfinance has no statements endpoint (its ``get_statements`` is always "no data"),
    so it is not a useful fallback here; the refresh pipeline uses the same pair.
    """
    return [
        _StatementSourceAdapter(EdgarProvider(), rank=0),
        _StatementSourceAdapter(YahooStatementsProvider(), rank=1),
    ]


async def statements_sync_job(session: AsyncSession) -> dict[str, Any]:
    """Nightly statement sync (EDGAR for US names, Yahoo statements for Europe/gaps)."""
    tickers = await _active_tickers(session)
    result = await sync_statements(session, _statement_sources(), tickers)
    return {"succeeded": len(result.succeeded), "failed": len(result.failed)}


class _StatementSourceAdapter:
    """Adapts a DataProvider to the StatementSource protocol."""

    def __init__(self, provider: Any, rank: int = 0) -> None:
        self._provider = provider
        self.name: str = provider.name
        self.rank = rank

    async def get_statements(self, ticker: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = await self._provider.get_statements(ticker)
        return rows


async def news_sync_us_job(session: AsyncSession) -> dict[str, Any]:
    """Hourly US news sync (Finnhub)."""
    tickers = await _active_tickers(session)
    eu = await _eu_tickers(session)
    us = [t for t in tickers if t not in eu]
    result = await sync_news(session, _news_chain(), us)
    return {"inserted": result.inserted, "duplicates": result.duplicates_skipped}


async def news_sync_eu_job(session: AsyncSession) -> dict[str, Any]:
    """4-hourly EU news sync (yfinance)."""
    eu = await _eu_tickers(session)
    result = await sync_news(session, _news_chain(), sorted(eu), eu_tickers=eu)
    return {"inserted": result.inserted, "duplicates": result.duplicates_skipped}


async def analyst_sync_job(session: AsyncSession) -> dict[str, Any]:
    """Daily analyst consensus sync (Finnhub US + yfinance targets)."""
    tickers = await _active_tickers(session)
    result = await sync_analyst_data(session, _analyst_chain(), tickers)
    return {"succeeded": len(result.succeeded), "failed": len(result.failed)}


async def ml_scoring_job(session: AsyncSession) -> dict[str, Any]:
    """Nightly ML model training + inference feeding the ML pillar."""
    from app.ml.job import ml_scoring_job as run

    return await run(session)


async def calendar_sync_job(session: AsyncSession) -> dict[str, Any]:
    """Daily earnings-calendar sync."""
    tickers = await _active_tickers(session)
    chain = _analyst_chain()
    result = await sync_calendar(session, chain, tickers)
    return {"succeeded": len(result.succeeded), "failed": len(result.failed)}


async def fx_sync_job(session: AsyncSession) -> dict[str, Any]:
    """Daily FX rate sync for base-currency conversion."""
    result = await sync_fx_rates(session, _price_chain(), _BASE_FX_PAIRS)
    return {"succeeded": len(result.succeeded), "failed": len(result.failed)}


async def bond_yield_sync_job(session: AsyncSession) -> dict[str, Any]:
    """Weekly FRED AAA sync for the Graham baseline (§6.6)."""
    from app.ingestion.base import DataProvider

    class FredProvider(DataProvider):
        """FRED AAA provider (free API key)."""

        name = "fred"

        async def get_bond_yields(self, series: str) -> list[dict[str, Any]]:
            import httpx

            key = os.environ.get("FRED_API_KEY", "")
            if not key:
                from app.ingestion.base import NoDataError

                raise NoDataError("fred: no API key configured")
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(
                    "https://api.stlouisfed.org/fred/series/observations",
                    params={
                        "series_id": series,
                        "api_key": key,
                        "file_type": "json",
                        "sort_order": "desc",
                        "limit": 10,
                    },
                )
            if response.status_code != 200:
                from app.ingestion.base import ProviderError

                raise ProviderError(f"fred: HTTP {response.status_code}")
            try:
                payload = response.json()
            except ValueError as exc:
                from app.ingestion.base import ProviderError

                raise ProviderError("fred: invalid JSON") from exc
            observations = payload.get("observations", []) if isinstance(payload, dict) else []
            return [
                {"date": obs.get("date"), "value": obs.get("value")}
                for obs in observations
                if isinstance(obs, dict) and obs.get("value") not in (None, ".", "")
            ]

    result = await sync_bond_yields(session, FredProvider(), "AAA")
    return {"succeeded": len(result.succeeded), "failed": len(result.failed)}


async def derived_fundamentals_job(session: AsyncSession) -> dict[str, Any]:
    """Derive valuation ratios from EDGAR statements + Yahoo chart prices/dividends."""
    from app.sync.derived_fundamentals import derived_fundamentals_job as run

    return await run(session)


async def sentiment_scoring_job(session: AsyncSession) -> dict[str, Any]:
    """Score unscored news items with FinBERT (+ optional ABSA)."""
    from app.nlp.job import sentiment_scoring_job as run

    return await run(session)


async def scoring_run_job(session: AsyncSession) -> dict[str, Any]:
    """Nightly scoring run after the syncs (design §5.3 job 7)."""
    from app.scoring.job import scoring_run_job as run

    return await run(session)


async def canary_probe_job(session: AsyncSession) -> dict[str, Any]:
    """Every-15-min canary: one lightweight request per provider/domain.

    Each provider is probed on a domain it actually covers (Finnhub on
    news, yfinance on prices) — probing a provider on an uncovered domain
    would record a permanent false failure. Repeated failures open the
    provider's circuit breaker (§5.3 job 9) before bulk jobs run against
    a dead source.
    """
    from app.ingestion.base import DataProvider

    # (provider, claimed domain) pairs — one lightweight call each.
    probes: list[tuple[DataProvider, str]] = [(YFinanceProvider(), "prices")]
    finnhub = _finnhub()
    if finnhub is not None:
        probes.append((finnhub, "news"))

    suite = ContractSuite(
        [provider for provider, _ in probes],
        domains={provider.name: (domain,) for provider, domain in probes},
    )
    results = await suite.run()
    failed = suite.failed_providers(results)
    await record_provider_health(session, results)
    return {"checks": len(results), "failed_providers": failed}


# Consecutive failed canaries before a provider/domain is reported "open".
_CANARY_OPEN_AFTER = 3


async def record_provider_health(session: AsyncSession, results: list[Any]) -> None:
    """Persist canary outcomes per provider/domain in ``provider_health`` (committed).

    A provider/domain passes when every check passed. Statuses: ``healthy`` (last probe
    passed), ``degraded`` (failing, fewer than 3 in a row), ``open`` (3+ in a row).
    """
    from app.db.models import ProviderHealth

    outcome: dict[tuple[str, str], bool] = {}
    for result in results:
        key = (result.provider, result.domain)
        outcome[key] = outcome.get(key, True) and bool(result.passed)
    now = datetime.now(UTC)
    for (provider, domain), passed in outcome.items():
        row = (
            await session.execute(
                select(ProviderHealth).where(
                    ProviderHealth.provider == provider, ProviderHealth.domain == domain
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = ProviderHealth(provider=provider, domain=domain, consecutive_failures=0)
            session.add(row)
        if passed:
            row.last_success_at, row.consecutive_failures, row.status = now, 0, "healthy"
        else:
            row.last_failure_at = now
            row.consecutive_failures = (row.consecutive_failures or 0) + 1
            row.status = "open" if row.consecutive_failures >= _CANARY_OPEN_AFTER else "degraded"
    await session.commit()
