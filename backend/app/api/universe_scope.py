"""Analysis-scope endpoints: the common core universe versus every screened company.

- ``GET /api/v1/universe/scope`` — the current scope and the size of both sets.
- ``PUT /api/v1/universe/scope`` — switch scope (409 while a refresh or ML run is active).

The core universe (S&P 500 + Nasdaq-100 + Euro Stoxx 50 + DAX, a few hundred names) is
the default; ``full`` analyses every active company (10,000+). All routes go through
:func:`require_admin` (working agreement §2).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import ml as ml_api
from app.api import pipeline as pipeline_api
from app.api.admin import require_admin
from app.api.deps import get_db_session
from app.db.models import Company
from app.pipeline.controller import ACTIVE_STATES
from app.universe import UniverseScope, load_scope, save_scope, scope_filter

router = APIRouter(
    prefix="/api/v1/universe/scope",
    tags=["universe"],
    dependencies=[Depends(require_admin)],
)

_DB_SESSION = Depends(get_db_session)


class ScopeBody(BaseModel):
    """Request body of ``PUT /universe/scope``."""

    scope: UniverseScope = Field(description="core = index members (default) | full = everything")


class ScopeStatus(BaseModel):
    """The analysis scope and the size of each choice."""

    scope: UniverseScope = Field(description="The scope refreshes and analysis currently use")
    core_count: int = Field(description="Active S&P 500 / Nasdaq-100 / Euro Stoxx 50 / DAX names")
    full_count: int = Field(description="Every active company in the screened universe")


async def _status(session: AsyncSession) -> ScopeStatus:
    async def count(scope: UniverseScope) -> int:
        return int(
            await session.scalar(
                select(func.count()).select_from(Company).where(scope_filter(scope))
            )
            or 0
        )

    return ScopeStatus(
        scope=await load_scope(session),
        core_count=await count("core"),
        full_count=await count("full"),
    )


@router.get("", response_model=ScopeStatus)
async def get_scope(session: AsyncSession = _DB_SESSION) -> ScopeStatus:
    """The current analysis scope with the number of companies each choice covers."""
    return await _status(session)


@router.put("", response_model=ScopeStatus)
async def set_scope(body: ScopeBody, session: AsyncSession = _DB_SESSION) -> ScopeStatus:
    """Choose the analysis scope used by refreshes, scoring and ML training."""
    active = (
        pipeline_api.controller().status().state in ACTIVE_STATES
        or ml_api._controller.status().state in ACTIVE_STATES
    )
    if active:
        raise HTTPException(status_code=409, detail="Wait for the running refresh to finish.")
    await save_scope(session, body.scope)
    return await _status(session)
