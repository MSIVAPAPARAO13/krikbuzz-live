"""SQLAlchemy 2.x engine and connectivity probe.

What lives here:
- The engine: the process-wide pool of database connections, created lazily
  (importing this module opens no connection).
- The SELECT 1 connectivity check used at application startup.

Pooling choices:
- pool_pre_ping: validates each pooled connection before use, so a PostgreSQL
  restart invalidates stale connections instead of surfacing errors.
- pool_size/max_overflow: up to 5 idle pooled connections plus 10 short-lived
  overflow connections under burst load.
- pool_recycle: connections older than 30 minutes are replaced to avoid
  server-side idle timeouts.
- No tables or migrations are created here; the domain schema arrives in a
  later phase.
"""

import logging

from sqlalchemy import create_engine, text

from app.core.config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()


def build_database_url() -> str:
    """Resolve and validate the runtime database URL without logging secrets."""
    try:
        return settings.effective_database_url()
    except (RuntimeError, ValueError) as exc:
        logger.error("Invalid database startup configuration: %s", exc)
        raise RuntimeError(str(exc)) from None


engine = create_engine(
    build_database_url(),
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_timeout=30,
    pool_recycle=1800,
)


def check_database_connection() -> None:
    """Run a lightweight connectivity probe (SELECT 1).

    Raises:
        sqlalchemy.exc.OperationalError: if PostgreSQL is unreachable.
        sqlalchemy.exc.DBAPIError: for other driver-level failures.
    """
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def dispose_engine() -> None:
    """Close all pooled connections during application shutdown."""
    engine.dispose()
