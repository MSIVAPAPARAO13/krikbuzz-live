"""Health endpoint.

Kept deliberately dependency-free so orchestrators get a fast answer even
when PostgreSQL or Redis is degraded. Infrastructure checks run at startup
(see app.main lifespan) and in the connectivity tests.
"""

from fastapi import APIRouter

from app.core.config import get_settings

settings = get_settings()

router = APIRouter(prefix=settings.api_prefix, tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness probe for the API service."""
    return {"status": "ok"}
