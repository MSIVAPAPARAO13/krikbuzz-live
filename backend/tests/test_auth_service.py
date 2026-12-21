"""AuthService signup/login tests.

Runs only against the dedicated disposable ``krikbuzz_auth_test`` database:
created and migrated per session, reset (users table cleared) after every
scenario, dropped at session end. The development database is never touched.
"""

import os
import uuid
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, delete, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.models import User
from app.repositories import UserRepository
from app.services.auth_service import AuthUserResult, build_auth_service
from app.services.errors import DuplicateEmailError, InvalidCredentialsError

TEST_DB_NAME = "krikbuzz_auth_test"


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def auth_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL unavailable; auth tests skipped. ({exc.orig})")
        raise

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = _url_string(
        _url_for(TEST_DB_NAME)
    )
    engine = create_engine(_url_string(_url_for(TEST_DB_NAME)))
    try:
        command.upgrade(Config("alembic.ini"), "head")
        yield engine
    finally:
        engine.dispose()
        os.environ.pop("KRIKBUZZ_MIGRATION_DATABASE_URL", None)
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
        admin.dispose()


@pytest.fixture()
def session(auth_engine):
    factory = sessionmaker(bind=auth_engine, expire_on_commit=False)
    db = factory()
    yield db
    db.rollback()
    # Users created by successful signups must not leak between scenarios;
    # clearing the users table is safe (no trigger protects it) because these
    # rows have no predictions/chat children.
    db.execute(delete(User))
    db.commit()
    db.close()


def _unique_email() -> str:
    return f"fan-{uuid.uuid4().hex[:10]}@example.com"


# ---------------------------------------------------------------------- signup
def test_signup_success_returns_safe_fan_result(session):
    service = build_auth_service(session)
    email = _unique_email()
    result = service.signup(email, "password123", "Ravi")

    assert isinstance(result, AuthUserResult)
    assert result.email == email
    assert result.display_name == "Ravi"
    assert result.role == "fan"
    assert result.is_active is True
    assert result.id > 0
    # Safe result carries no password material.
    assert not hasattr(result, "password_hash")
    assert "password_hash" not in result.__dict__
    assert vars(result).keys() == {
        "id",
        "email",
        "display_name",
        "role",
        "is_active",
        "created_at",
    }


def test_signup_stores_argon2id_hash_and_password_verifies(session):
    service = build_auth_service(session)
    email = _unique_email()
    service.signup(email, "password123", "Ravi")

    stored = UserRepository(session).get_by_email(email)
    assert stored.password_hash.startswith("$argon2id$")
    assert stored.password_hash != "password123"
    assert verify_password("password123", stored.password_hash) is True
    assert verify_password("wrong-password", stored.password_hash) is False


def test_signup_duplicate_email_is_rejected_with_domain_error(session):
    service = build_auth_service(session)
    email = _unique_email()
    service.signup(email, "password123", "Ravi")
    with pytest.raises(DuplicateEmailError):
        service.signup(email.upper(), "another-pass-1", "Second")
    # No plaintext/hash material in the domain error message.
    assert "argon2" not in str(DuplicateEmailError())
    assert "password" not in str(DuplicateEmailError())


def test_signup_email_normalization_is_consistent(session):
    service = build_auth_service(session)
    email = _unique_email()
    padded = f"  {email.upper()}  "
    result = service.signup(padded, "password123", "  Ravi  ")
    assert result.email == email
    assert UserRepository(session).get_by_email(email.upper()).id == result.id
    with pytest.raises(DuplicateEmailError):
        service.signup(f"  {email.upper()}  ", "another-pass-1", "Second")


def test_signup_role_is_always_server_assigned_fan(session):
    service = build_auth_service(session)
    result = service.signup(_unique_email(), "password123", "Ravi")
    stored = UserRepository(session).get_by_email(result.email)
    assert stored.role == "fan"
    # The service contract exposes no role parameter at all (bound-method
    # signatures exclude ``self``).
    import inspect

    signature = inspect.signature(service.signup)
    assert set(signature.parameters) == {"email", "password", "name"}


def test_signup_concurrent_duplicate_is_caught_by_unique_index(session):
    service = build_auth_service(session)
    email = _unique_email()
    # Simulate the race: another request committed the same normalized email
    # after this service's pre-check, so defeat the pre-check and force the
    # database functional unique index to be the final protection.
    other = sessionmaker(bind=session.get_bind(), expire_on_commit=False)()
    try:
        other.add(
            User(
                email=email,
                password_hash=hash_password("password123"),
                display_name="Racer",
            )
        )
        other.commit()
    finally:
        other.close()

    with patch.object(
        UserRepository, "email_exists", lambda self, value: False
    ):
        with pytest.raises(DuplicateEmailError):
            service.signup(email, "password123", "Ravi")

    # The failed transaction rolled back and the session is usable again.
    fresh_email = _unique_email()
    assert service.signup(fresh_email, "password123", "Ravi").email == fresh_email


def test_signup_failure_rolls_back_and_session_stays_usable(session):
    service = build_auth_service(session)
    email = _unique_email()
    # Force a non-duplicate integrity failure (CHECK constraint on role);
    # the violation surfaces at flush time.
    session.add(
        User(
            email=email,
            password_hash=hash_password("password123"),
            display_name="BadRole",
            role="superadmin",
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    # Service signup still works afterwards on a clean transaction.
    assert service.signup(email, "password123", "Ravi").role == "fan"


def test_signup_transaction_is_service_owned(session):
    service = build_auth_service(session)
    with patch.object(
        session, "commit", wraps=session.commit
    ) as commit_spy, patch.object(
        session, "rollback", wraps=session.rollback
    ) as rollback_spy:
        service.signup(_unique_email(), "password123", "Ravi")
    assert commit_spy.call_count == 1
    assert rollback_spy.call_count == 0


def test_repository_create_never_commits(session):
    repo = UserRepository(session)
    with patch.object(
        session, "commit", wraps=session.commit
    ) as commit_spy:
        user = repo.create(
            email=_unique_email(),
            password_hash=hash_password("password123"),
            display_name="Ravi",
        )
        assert user.id > 0
    assert commit_spy.call_count == 0
    session.rollback()


# ----------------------------------------------------------------------- login
def test_login_success_with_correct_credentials(session):
    service = build_auth_service(session)
    email = _unique_email()
    service.signup(email, "password123", "Ravi")

    result = service.login(f"  {email.upper()}  ", "password123")
    assert isinstance(result, AuthUserResult)
    assert result.email == email
    assert not hasattr(result, "password_hash")


def test_login_wrong_password_and_unknown_email_share_domain_error(session):
    service = build_auth_service(session)
    email = _unique_email()
    service.signup(email, "password123", "Ravi")

    wrong_password = pytest.raises(InvalidCredentialsError)
    unknown_email = pytest.raises(InvalidCredentialsError)

    with wrong_password as wrong:
        service.login(email, "not-the-password")
    with unknown_email as unknown:
        service.login("ghost@example.com", "password123")
    assert type(wrong.value) is type(unknown.value) is InvalidCredentialsError
    assert str(wrong.value) == str(unknown.value) == "invalid email or password"


def test_login_inactive_account_is_rejected(session):
    service = build_auth_service(session)
    email = _unique_email()
    service.signup(email, "password123", "Ravi")
    stored = UserRepository(session).get_by_email(email)
    stored.is_active = False
    session.commit()
    with pytest.raises(InvalidCredentialsError):
        service.login(email, "password123")


def test_login_preserves_password_whitespace(session):
    service = build_auth_service(session)
    email = _unique_email()
    padded = "  password123  "
    service.signup(email, padded, "Ravi")

    assert service.login(email, padded).email == email
    with pytest.raises(InvalidCredentialsError):
        service.login(email, padded.strip())


def test_login_is_read_only_and_never_commits(session):
    service = build_auth_service(session)
    email = _unique_email()
    service.signup(email, "password123", "Ravi")
    session.rollback()

    with patch.object(
        session, "commit", wraps=session.commit
    ) as commit_spy, patch.object(
        session, "rollback", wraps=session.rollback
    ) as rollback_spy:
        service.login(email, "password123")
    assert commit_spy.call_count == 0
    assert rollback_spy.call_count == 0
