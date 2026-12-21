"""User persistence queries.

Repositories own SQL only: they accept an injected Session, return model
objects (or booleans), never commit or roll back, and never touch HTTP
concerns. Email lookup compares lowercased values so the service-layer
canonicalisation and the database's functional unique index agree even if a
caller forgets to lowercase.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import User


class UserRepository:
    """Read-oriented access to the users table plus fan creation."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, user_id: int) -> User | None:
        """Return the user with the internal id, or None."""
        return self._session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        """Return the user with the given email (case-insensitive), or None."""
        statement = select(User).where(
            func.lower(User.email) == email.strip().lower()
        )
        return self._session.scalar(statement)

    def email_exists(self, email: str) -> bool:
        """Return True when a user already owns the email."""
        statement = select(User.id).where(
            func.lower(User.email) == email.strip().lower()
        )
        return self._session.scalar(statement.limit(1)) is not None

    def create(
        self,
        *,
        email: str,
        password_hash: str,
        display_name: str,
        role: str = "fan",
    ) -> User:
        """Stage a new user and flush to obtain database-generated values.

        Transaction boundaries stay with the caller/service: this method only
        add/flushes; it never commits or rolls back. Physical deletion is
        intentionally absent.
        """
        user = User(
            email=email,
            password_hash=password_hash,
            display_name=display_name,
            role=role,
        )
        self._session.add(user)
        self._session.flush()
        return user

