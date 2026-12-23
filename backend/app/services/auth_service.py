"""Authentication service: signup and login use cases.

Transaction ownership: this service owns write boundaries. Signup commits
after staging the user; any failure rolls the session back so the pooled
connection is clean and the caller receives a transport-independent domain
error. Login is read-only and never commits.

Security posture:
- Emails are normalised (strip + lowercase) exactly once here, matching the
  database's functional unique index ``uq_users_email_lower``.
- Passwords are never trimmed, lowercased or otherwise normalised; they are
  hashed with the existing Argon2id utility (``app.core.security``), which is
  the only place hashing/verification lives.
- Public signup always assigns the server-side role 'fan'; there is no role
  parameter anywhere on the signup path.
- Safe service results carry no password material; the underlying model row
  keeps its hash for login verification only.
- Unknown email and wrong password raise the identical
  ``InvalidCredentialsError``; messages never reveal which part failed.
- An inactive account (``users.is_active = false``) fails login with the same
  ``InvalidCredentialsError``.

Out of scope: JWT/tokens, HTTP endpoints/status mapping, authorization,
password reset and email verification.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import User
from app.repositories import UserRepository
from app.services.errors import DuplicateEmailError, InvalidCredentialsError

# Exact name of the functional unique index created by migration
# k2_phase2_initial (verified against the applied PostgreSQL schema).
_EMAIL_UNIQUE_CONSTRAINT = "uq_users_email_lower"


@dataclass(frozen=True)
class AuthUserResult:
    """Safe authentication result: user identity without password material."""

    id: int
    email: str
    display_name: str
    role: str
    is_active: bool
    created_at: datetime


def _safe_result(user: User) -> AuthUserResult:
    return AuthUserResult(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
    )


def _normalize_email(email: str) -> str:
    """Canonical email form: surrounding whitespace removed, lowercased."""
    return email.strip().lower()


def _is_duplicate_email_violation(exc: IntegrityError) -> bool:
    """Return True only for the users email uniqueness violation.

    PostgreSQL reports the violated unique index in the psycopg diagnostic
    (``exc.orig.diag.constraint_name``); the message text is used only as a
    defensive fallback. Unrelated integrity errors must propagate untouched
    so they are never mislabelled as duplicate emails.
    """
    orig = exc.orig
    diagnostic = getattr(orig, "diag", None)
    constraint_name = getattr(diagnostic, "constraint_name", None)
    if constraint_name:
        return constraint_name == _EMAIL_UNIQUE_CONSTRAINT
    detail = f"{orig}".lower()
    return _EMAIL_UNIQUE_CONSTRAINT in detail or (
        "users" in detail and "lower(email)" in detail and "unique" in detail
    )


class AuthService:
    """Signup and login coordination over UserRepository."""

    def __init__(self, session: Session, repository: UserRepository) -> None:
        self._session = session
        self._repository = repository

    def signup(self, email: str, password: str, name: str) -> AuthUserResult:
        """Register a new fan and return a safe result.

        Raises:
            DuplicateEmailError: the normalized email is already registered
                (detected either by the pre-check or, under a concurrent
                signup race, by the database unique index).
            ValueError: the password is empty/whitespace-only (propagated
                from the Argon2id utility without echoing any material).
        """
        normalized = _normalize_email(email)
        if self._repository.email_exists(normalized):
            raise DuplicateEmailError()

        password_hash = hash_password(password)
        try:
            # Repository only stages/flushes; the service owns the boundary.
            # The flush itself can raise IntegrityError when a concurrent
            # signup committed the same normalized email between our
            # pre-check and this INSERT, so both the flush and the commit
            # live inside the same integrity guard.
            user = self._repository.create(
                email=normalized,
                password_hash=password_hash,
                display_name=name.strip(),
                role="fan",
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if _is_duplicate_email_violation(exc):
                raise DuplicateEmailError() from exc
            raise
        return _safe_result(user)

    def login(self, email: str, password: str) -> AuthUserResult:
        """Authenticate credentials and return a safe result.

        Raises:
            InvalidCredentialsError: for an unknown email, a wrong password
                or an inactive account - always the same error.
        """
        normalized = _normalize_email(email)
        user = self._repository.get_by_email(normalized)
        if user is None or not user.is_active:
            raise InvalidCredentialsError()
        if not verify_password(password, user.password_hash):
            raise InvalidCredentialsError()
        return _safe_result(user)

    def provision_admin(self, email: str, password: str, name: str) -> AuthUserResult:
        """Operator-only creation of a new admin user; never promotes existing fans."""
        normalized = _normalize_email(email)
        if self._repository.email_exists(normalized):
            raise DuplicateEmailError()

        trimmed_name = name.strip()
        if not trimmed_name or len(trimmed_name) > 50:
            raise ValueError("display name must be between 1 and 50 characters")
        if not password or not password.strip() or len(password) < 8 or len(password) > 128:
            raise ValueError("password must be between 8 and 128 characters and not blank")

        password_hash = hash_password(password)
        try:
            user = self._repository.create(
                email=normalized,
                password_hash=password_hash,
                display_name=trimmed_name,
                role="admin",
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if _is_duplicate_email_violation(exc):
                raise DuplicateEmailError() from exc
            raise
        return _safe_result(user)


def build_auth_service(session: Session) -> AuthService:
    """Factory used by FastAPI dependency providers."""
    return AuthService(session, UserRepository(session))
