"""FastAPI application factory and entry point."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    admin_router,
    company_analysis_router,
    company_detail_router,
    company_router,
    compare_router,
    ml_router,
    pipeline_router,
    portfolio_router,
    ranking_router,
    sentiment_router,
    universe_scope_router,
)
from app.api.company_financials import router as company_financials_router
from app.core.config import Settings, get_settings
from app.core.errors import CorrelationIdMiddleware, install_error_handlers
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Log startup and shutdown with structured events."""
    settings: Settings = app.state.settings
    configure_logging(settings.log_level)
    logger.info("application_startup", host=settings.api_host, port=settings.api_port)
    yield
    logger.info("application_shutdown")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application.

    Args:
        settings: Optional pre-built settings (used by tests); loaded from the
            environment when omitted.

    Returns:
        Configured FastAPI instance with CORS locked to the configured origins.
    """
    if settings is None:
        settings = get_settings()

    app = FastAPI(
        title="FinAnalyzer 2 API",
        version="0.1.0",
        description=(
            "Ranked long-term investment analysis. "
            "Not financial advice — see the product disclaimer."
        ),
        lifespan=lifespan,
    )
    app.state.settings = settings

    # Correlation ID first (outermost) so error handlers can read it.
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        """Liveness probe: no auth, no database round-trip."""
        return {"status": "ok"}

    @app.get("/api/v1/healthz", tags=["health"])
    async def healthz_v1(request: Request) -> dict[str, str]:
        """Versioned health probe reporting configured feature flags."""
        app_settings = cast(Settings, request.app.state.settings)
        return {
            "status": "ok",
            "narrative_llm_enabled": str(app_settings.narrative_llm_enabled).lower(),
        }

    app.include_router(admin_router)
    app.include_router(pipeline_router)
    app.include_router(ml_router)
    app.include_router(universe_scope_router)
    app.include_router(ranking_router)
    app.include_router(sentiment_router)
    app.include_router(company_router)
    app.include_router(company_detail_router)
    app.include_router(company_financials_router)
    app.include_router(company_analysis_router)
    app.include_router(compare_router)
    app.include_router(portfolio_router)

    return app


def get_app() -> FastAPI:
    """Return the module-level app instance, building it on first use.

    Deferred so importing ``app.main`` never requires environment variables
    (tests import the module to reach ``create_app``).
    """
    global _app
    if _app is None:
        _app = create_app()
    return _app


_app: FastAPI | None = None
