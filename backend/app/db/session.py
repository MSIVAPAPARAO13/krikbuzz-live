"""Session factory and the FastAPI database-session dependency.

- SessionLocal: the sessionmaker bound to the engine in app.db.database.
- get_db: FastAPI dependency that opens one session per request and always
  closes it afterwards, so connections return to the pool instead of leaking.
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
    finally:
        db.close()
