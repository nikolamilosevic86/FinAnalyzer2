"""API route modules."""

from app.api.admin import router as admin_router
from app.api.ranking import router as ranking_router

__all__ = ["admin_router", "ranking_router"]
