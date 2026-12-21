"""User service (read-only foundation).

Coordinates UserRepository and applies business rules that do not belong in
SQL. No write operations exist yet; when signup arrives, this service will
own the transaction boundary (commit on success, rollback on failure).
Authentication, hashing and JWTs are explicitly out of scope here.
"""

from sqlalchemy.orm import Session

from app.repositories import UserRepository
from app.services.errors import NotFoundError


class UserService:
    """Read-oriented user use cases."""

    def __init__(self, repository: UserRepository) -> None:
        self._repository = repository

    def get_user_by_email(self, email: str):
        """Return the user for the email, or None."""
        return self._repository.get_by_email(email)

    def require_user_by_email(self, email: str):
        """Return the user for the email or raise NotFoundError."""
        user = self._repository.get_by_email(email)
        if user is None:
            raise NotFoundError("user", email)
        return user


def build_user_service(session: Session) -> UserService:
    """Factory used by FastAPI dependency providers."""
    return UserService(UserRepository(session))
