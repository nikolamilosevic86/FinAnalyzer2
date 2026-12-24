"""Admin & health endpoints (P1.7, design §7.2).

All admin routes go through the shared :func:`require_admin` dependency —
never inline auth checks in handlers (working agreement §2). In v1 there
is no auth (single-user, localhost-bound); the dependency is the single
seam where a token check can be added later without touching handlers.

Endpoints:

- ``POST /admin/refresh?scope=…`` — start a sync/scoring job by bounded scope.
- ``GET  /admin/health`` — provider status + per-domain freshness.
- ``GET  /admin/providers`` — per-provider/domain status.
- ``POST /admin/providers/{name}/test`` — run the contract suite for one
  provider (§5.1.2).
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session
from app.core.logging import get_logger
from app.ingestion.chain import ProviderChain
from app.ingestion.contract import ContractResult, ContractSuite
from app.ingestion.edgar import EdgarProvider
from app.ingestion.finnhub import FinnhubProvider
from app.ingestion.yfinance import YFinanceProvider
from app.sync.freshness import freshness_map

logger = get_logger(__name__)

# Module-level singleton for Depends defaults (ruff B008).
_DB_SESSION = Depends(get_db_session)

# Bounded refresh scopes (§7.2); validated by FastAPI, never free text.
RefreshScope = Literal[
    "universe",
    "prices",
    "fundamentals",
    "news",
    "analysts",
    "statements",
    "scoring",
    "derived",
    "sentiment",
]

# Scope → scheduler job (app.core.scheduler.build_registry).
_SCOPE_JOBS: dict[str, str] = {
    "universe": "universe_refresh",
    "prices": "price_sync",
    "fundamentals": "fundamentals_sync",
    "news": "news_sync_us",
    "analysts": "analyst_sync",
    "statements": "statements_sync",
    "scoring": "scoring_run",
    "derived": "derived_fundamentals",
    "sentiment": "sentiment_scoring",
}

# Strong references to in-flight background jobs (asyncio keeps weak refs).
_RUNNING_JOBS: set[asyncio.Task[None]] = set()


async def require_admin() -> None:
    """Shared admin dependency (v1: no-op; localhost-bound deployment).

    The single seam for adding an auth token check later without touching
    any handler (working agreement §2).
    """
    return


class FreshnessEntry(BaseModel):
    """One domain's freshness state."""

    domain: str = Field(description="Data domain (prices, news, …)")
    level: str = Field(description="ok | amber | red")
    as_of: str | None = Field(default=None, description="Latest data timestamp (ISO)")
    age_hours: float | None = Field(default=None, description="Age in hours")


class HealthResponse(BaseModel):
    """Response of ``GET /admin/health``."""

    status: str = Field(default="ok", description="Overall status")
    freshness: list[FreshnessEntry] = Field(description="Per-domain freshness")
    providers: list[dict[str, Any]] = Field(description="Per-provider status")


class ProviderStatus(BaseModel):
    """One provider's registration status."""

    name: str = Field(description="Provider name")
    domains: list[str] = Field(description="Domains the provider covers")
    status: str = Field(default="unknown", description="healthy | degraded | open | unknown")


class ProvidersResponse(BaseModel):
    """Response of ``GET /admin/providers``."""

    providers: list[ProviderStatus] = Field(description="Registered providers")


class ProviderTestResponse(BaseModel):
    """Response of ``POST /admin/providers/{name}/test``."""

    provider: str = Field(description="Provider under test")
    results: list[dict[str, Any]] = Field(description="Contract-suite results")


class RefreshResponse(BaseModel):
    """Response of ``POST /admin/refresh``."""

    scope: str = Field(description="The triggered scope")
    job: str = Field(description="The scheduler job started for the scope")
    status: str = Field(default="started", description="Trigger status")


def _provider_chain() -> ProviderChain:
    """The default provider chain (mirrors app.jobs wiring)."""
    import os

    providers: list[Any] = []
    key = os.environ.get("FINNHUB_API_KEY", "")
    if key:
        providers.append(FinnhubProvider(api_key=key))
    providers.append(YFinanceProvider())
    return ProviderChain(providers)


def _registered_providers() -> list[ProviderStatus]:
    """The provider registry with claimed domains (§5.1)."""
    return [
        ProviderStatus(
            name="edgar",
            domains=["universe", "statements"],
            status="unknown",
        ),
        ProviderStatus(
            name="finnhub",
            domains=["news", "analyst_data", "insider_tx", "calendar", "peers"],
            status="unknown",
        ),
        ProviderStatus(
            name="yfinance",
            domains=["prices", "fundamentals", "news", "statements", "fx_rates"],
            status="unknown",
        ),
    ]


def _chain_status(chain: ProviderChain, provider_name: str) -> str:
    """Health status of one provider; ``unknown`` when not in the chain."""
    try:
        return chain.health_status(provider_name)
    except KeyError:
        return "unknown"


# Mounted under /api/v1 like every other router — the frontend proxy only
# forwards /api/*, so an unprefixed /admin is unreachable from the UI.
router = APIRouter(prefix="/api/v1/admin", dependencies=[Depends(require_admin)])


async def _run_job_in_background(job_name: str) -> None:
    """Run one registry job with its own session; failures are logged only."""
    from app.core.scheduler import build_registry, run_job
    from app.db.session import get_session_factory

    async with get_session_factory()() as session:
        try:
            await run_job(session, build_registry(), job_name)
        except Exception as exc:  # noqa: BLE001 — audited in refresh_log by run_job
            logger.error("admin_refresh_job_failed", job=job_name, error=str(exc))


def _start_job(job_name: str) -> None:
    """Start ``job_name`` as a background task (audited in ``refresh_log``)."""
    task = asyncio.get_running_loop().create_task(_run_job_in_background(job_name))
    _RUNNING_JOBS.add(task)
    task.add_done_callback(_RUNNING_JOBS.discard)


@router.post("/refresh", response_model=RefreshResponse, status_code=202)
async def trigger_refresh(scope: RefreshScope) -> RefreshResponse:
    """Start the sync/scoring job for a bounded scope (design §7.2).

    The job runs in the background (progress and failures are audited in
    ``refresh_log``); the request returns immediately with 202.

    Args:
        scope: The bounded job scope.

    Returns:
        Acknowledgement with the scope and the started job name.
    """
    job_name = _SCOPE_JOBS[scope]
    _start_job(job_name)
    logger.info("admin_refresh_triggered", scope=scope, job=job_name)
    return RefreshResponse(scope=scope, job=job_name)


@router.get("/health", response_model=HealthResponse)
async def admin_health(session: AsyncSession = _DB_SESSION) -> HealthResponse:
    """Provider health + per-domain freshness (design §7.2)."""
    freshness = await freshness_map(session)
    entries = [
        FreshnessEntry(
            domain=entry.domain,
            level=entry.level,
            as_of=entry.as_of.isoformat() if entry.as_of else None,
            age_hours=entry.age_hours,
        )
        for entry in freshness
    ]
    chain = _provider_chain()
    providers = [
        {"name": status.name, "status": _chain_status(chain, status.name)}
        for status in _registered_providers()
    ]
    worst = "ok"
    if any(entry.level == "red" for entry in entries):
        worst = "degraded"
    return HealthResponse(status=worst, freshness=entries, providers=providers)


@router.get("/providers", response_model=ProvidersResponse)
async def list_providers() -> ProvidersResponse:
    """Per-provider/domain status (design §7.2, §5.1.2)."""
    return ProvidersResponse(providers=_registered_providers())


async def run_provider_suite(provider_name: str) -> list[dict[str, Any]]:
    """Run the contract suite for one provider by name.

    Args:
        provider_name: The provider to test.

    Returns:
        Serialized :class:`ContractResult` rows.

    Raises:
        KeyError: The provider name is not registered.
    """
    registry: dict[str, tuple[Any, tuple[str, ...]]] = {
        "edgar": (EdgarProvider(), ("universe", "statements")),
        "yfinance": (YFinanceProvider(), ("prices", "fundamentals")),
    }
    finnhub_key = os.environ.get("FINNHUB_API_KEY", "")
    if finnhub_key:
        registry["finnhub"] = (
            FinnhubProvider(api_key=finnhub_key),
            ("news", "analyst_data", "insider_tx", "calendar", "peers"),
        )
    if provider_name not in registry:
        raise KeyError(provider_name)
    provider, domains = registry[provider_name]
    suite = ContractSuite([provider], domains={provider.name: domains})
    results: list[ContractResult] = await suite.run()
    return [
        {
            "provider": result.provider,
            "domain": result.domain,
            "check": result.check,
            "passed": result.passed,
            "detail": result.detail,
        }
        for result in results
    ]


@router.post("/providers/{name}/test", response_model=ProviderTestResponse)
async def test_provider(name: str) -> ProviderTestResponse:
    """Run the contract suite for one provider (design §7.2).

    Args:
        name: The provider name (validated against the registry).

    Returns:
        The contract-suite results.
    """
    try:
        results = await run_provider_suite(name)
    except KeyError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail=f"unknown provider: {name}") from exc
    return ProviderTestResponse(provider=name, results=results)
