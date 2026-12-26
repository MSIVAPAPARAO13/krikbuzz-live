"""Krikbuzz Live FastAPI application entry point.

Phase 1 scope: application wiring, infrastructure connectivity (PostgreSQL
via SQLAlchemy, Redis via an async client) and the health endpoint. Domain
APIs, models, WebSockets and AI features are intentionally absent until the
corresponding phases.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.admin_matches import admin_ref_router as admin_ref_router
from app.api.admin_matches import router as admin_matches_router
from app.api.admin_squads import router as admin_squads_router
from app.api.ask import router as ask_router
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.innings import admin_router as admin_innings_router
from app.api.innings import public_router as innings_router
from app.api.matches import router as matches_router
from app.api.predictions import router as predictions_router
from app.api.scoring import router as scoring_router
from app.api.ws import router as ws_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.database import check_database_connection, dispose_engine
from app.db.session import SessionLocal
from app.services.ai_provider import GeminiAIProvider
from app.services.commentary_service import (
    AICommentaryService,
    CommentaryWorker,
    sync_commentary_enqueuer,
)
from app.services.realtime import RealtimeHub, sync_ball_publisher
from app.services.redis_client import RedisConnectionManager, redis_manager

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
        app_redis = getattr(app.state, "redis_manager", redis_manager)
        await app_redis.connect()
    except Exception as exc:
        logger.exception(
            "Redis connectivity check failed. Verify that Redis is running "
            "and that REDIS_URL points at it."
        )
        raise RuntimeError("Redis is not reachable at startup.") from exc

    realtime_hub = getattr(app.state, "realtime", None)
    if realtime_hub is not None:
        await realtime_hub.start()

    commentary_worker = getattr(app.state, "commentary_worker", None)
    if commentary_worker is not None:
        await commentary_worker.start()

    logger.info("%s started (environment=%s)", settings.app_name, settings.environment)
    yield

    if commentary_worker is not None:
        await commentary_worker.stop()
    if realtime_hub is not None:
        await realtime_hub.stop()
    ai_provider = getattr(app.state, "ai_provider", None)
    if ai_provider is not None and hasattr(ai_provider, "close"):
        await ai_provider.close()
    sync_commentary_enqueuer.close()
    sync_ball_publisher.close()
    await app_redis.close()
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
    # Cross-origin access for the Vite dev server (http://localhost:5173)
    # and any explicitly configured additional origins. Wildcard origins are
    # deliberately avoided because allow_credentials=True forbids them.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        is_docs_path = request.url.path in ("/docs", "/redoc", "/openapi.json")
        if not (settings.debug and is_docs_path):
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
        if settings.environment.lower() == "production":
            peer_ip = request.client.host if request.client else None
            trusted = {ip.strip() for ip in settings.trusted_proxy_ips if ip.strip()}
            forwarded_proto = (
                request.headers.get("x-forwarded-proto", "").lower()
                if peer_ip in trusted
                else ""
            )
            if request.url.scheme == "https" or forwarded_proto == "https":
                response.headers.setdefault(
                    "Strict-Transport-Security",
                    "max-age=31536000; includeSubDomains",
                )
        return response
    app.state.redis_manager = RedisConnectionManager(settings.redis_url)
    app.state.realtime = RealtimeHub(app.state.redis_manager)
    app.state.ai_provider = GeminiAIProvider(settings)
    app.state.commentary_enqueuer = sync_commentary_enqueuer.enqueue
    app.state.commentary_worker = CommentaryWorker(
        session_factory=lambda: (
            getattr(app.state, "db_session_factory", None) or SessionLocal
        )(),
        redis_client_provider=lambda: app.state.redis_manager.client,
        publisher=app.state.realtime.publish_ball,
        commentary_service=AICommentaryService(
            provider=app.state.ai_provider, settings=settings
        ),
        settings=settings,
    )
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(matches_router)
    app.include_router(innings_router)
    app.include_router(admin_matches_router)
    app.include_router(admin_ref_router)
    app.include_router(admin_squads_router)
    app.include_router(admin_innings_router)
    app.include_router(scoring_router)
    app.include_router(predictions_router)
    app.include_router(chat_router)
    app.include_router(ask_router)
    app.include_router(ws_router)
    return app


app = create_app()
