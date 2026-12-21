"""Session factory and the FastAPI database-session dependency.

- SessionLocal: the sessionmaker bound to the engine in app.db.database.
- get_db: FastAPI dependency that opens one session per request, rolls back
  any uncommitted work when the request fails, and always closes the session
  so its connection returns to the engine pool.

Transaction ownership is deliberately explicit: the dependency never commits.
Write paths in the service layer own their commits; read paths never commit.
"""

from collections.abc import Generator

from sqlalchemy.orm import Session, sessionmaker

from app.db.database import engine

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Yield a request-scoped database session and guarantee its closure."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        # Release partial work so the pooled connection starts clean for the
        # next request; the original error propagates unchanged.
        db.rollback()
        raise
    finally:
        db.close()
