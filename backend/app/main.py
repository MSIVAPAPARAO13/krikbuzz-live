"""Krikbuzz Live FastAPI application entry point.

Phase 1 scope: application wiring, infrastructure connectivity (PostgreSQL
via SQLAlchemy, Redis via an async client) and the health endpoint. Domain
APIs, models, WebSockets and AI features are intentionally absent until the
corresponding phases.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router as health_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.database import check_database_connection, dispose_engine
from app.services.redis_client import redis_manager

logger = logging.getLogger("krikbuzz")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Verify infrastructure at startup and release it at shutdown."""
    settings = get_settings()

    try:
        check_database_connection()
    except Exception as exc:
        logger.exception(
            "PostgreSQL connectivity check failed. Verify that PostgreSQL is "
            "running and that DATABASE_URL points at it."
        )
        raise RuntimeError("PostgreSQL is not reachable at startup.") from exc

    try:
        await redis_manager.connect()
    except Exception as exc:
        logger.exception(
            "Redis connectivity check failed. Verify that Redis is running "
            "and that REDIS_URL points at it."
        )
        raise RuntimeError("Redis is not reachable at startup.") from exc

    logger.info("%s started (environment=%s)", settings.app_name, settings.environment)
    yield

    await redis_manager.close()
    dispose_engine()
    logger.info("%s shut down cleanly", settings.app_name)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        description=(
            "Real-time cricket match centre API: live scores, ball-by-ball "
            "updates, AI commentary, predictions and fan chat (delivered "
            "incrementally across project phases)."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(health_router)
    return app


app = create_app()
