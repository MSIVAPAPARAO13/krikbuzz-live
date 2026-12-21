"""SQLAlchemy 2.x engine, session factory and FastAPI dependency.

Connectivity notes:
- The engine uses the psycopg 3 driver (``postgresql+psycopg://`` URLs).
- Connections are created lazily by the pool; nothing connects at import time.
- ``pool_pre_ping`` recovers gracefully after PostgreSQL restarts.
- No schema or migrations are created in Phase 1; tables arrive in Phase 2.
"""

from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_timeout=30,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection() -> None:
    """Run a lightweight connectivity probe (SELECT 1).

    Raises:
        sqlalchemy.exc.OperationalError: if PostgreSQL is unreachable.
        sqlalchemy.exc.DBAPIError: for other driver-level failures.
    """
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
