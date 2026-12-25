"""API route modules."""

from app.api.admin import router as admin_router
from app.api.company import router as company_router
from app.api.company_analysis import router as company_analysis_router
from app.api.company_detail import router as company_detail_router
from app.api.compare import router as compare_router
from app.api.ml import router as ml_router
from app.api.pipeline import router as pipeline_router
from app.api.portfolio import router as portfolio_router
from app.api.ranking import router as ranking_router
from app.api.sentiment import router as sentiment_router
from app.api.universe_scope import router as universe_scope_router

__all__ = [
    "admin_router",
    "company_analysis_router",
    "company_detail_router",
    "company_router",
    "compare_router",
    "ml_router",
    "pipeline_router",
    "portfolio_router",
    "ranking_router",
    "sentiment_router",
    "universe_scope_router",
]
