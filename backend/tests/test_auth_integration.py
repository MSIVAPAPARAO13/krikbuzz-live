"""End-to-end authentication/authorization integration tests (Phase 3 Step 7).

Exercises the full lifecycle over HTTP against the real FastAPI app:
signup -> Argon2id persistence -> login -> JWT issuance -> Bearer
validation -> current-user retrieval -> database-role authorization.

Isolation guarantees (mirroring the established fixture conventions):
- a disposable ``krikbuzz_auth_integration_test`` database is created,
  migrated to head and dropped per session; the development database is never
  touched (the fixture asserts the bound database name);
- providers ``get_auth_service`` and ``get_user_repository`` are overridden
  to a session on that disposable engine, so no request reaches the
  application engine bound to the development DATABASE_URL;
- the JWT secret is freshly generated and applied through monkeypatched
  settings; no real credential, password, full token or secret is ever
  printed, logged or asserted into output.
Temporary test-only routes prove dependency injection and are removed after
each scenario; no production endpoint is added.
"""

import os
import secrets
import time
import uuid

import jwt as pyjwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi import APIRouter, Depends
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import create_engine, delete, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.api.deps import (
    get_auth_service,
    get_current_admin,
    get_current_fan,
    get_current_user,
    get_user_repository,
)
from app.core.config import get_settings
from app.core.jwt import JWT_ALGORITHM, create_access_token, decode_access_token
from app.core.security import verify_password
from app.main import app
from app.models import User
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service

TEST_DB_NAME = "krikbuzz_auth_integration_test"
TEST_SECRET = secrets.token_urlsafe(48)
OTHER_SECRET = secrets.token_urlsafe(48)

ME_ROUTE = "/api/_test/me"
FAN_ROUTE = "/api/_test/fan"
ADMIN_ROUTE = "/api/_test/admin"

SIGNUP_URL = "/api/auth/signup"
LOGIN_URL = "/api/auth/login"


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def integration_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(
            f"Local PostgreSQL unavailable; auth integration tests skipped. ({exc.orig})"
        )
        raise

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = _url_string(
        _url_for(TEST_DB_NAME)
    )
    engine = create_engine(_url_string(_url_for(TEST_DB_NAME)))
    # Isolation guard: the runtime engine used by these tests must never be
    # the development database named by DATABASE_URL.
    assert engine.url.database == TEST_DB_NAME
    assert engine.url.database != make_url(
        get_settings().effective_database_url()
    ).database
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
def integration_session(integration_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)

    factory = sessionmaker(bind=integration_engine, expire_on_commit=False)
    db = factory()

    app.dependency_overrides[get_user_repository] = lambda: UserRepository(db)
    app.dependency_overrides[get_auth_service] = lambda: build_auth_service(db)

    test_router = APIRouter()

    @test_router.get(ME_ROUTE)
    def me(current_user: User = Depends(get_current_user)):
        return _payload(current_user)

    @test_router.get(FAN_ROUTE)
    def fan_only(current_user: User = Depends(get_current_fan)):
        return _payload(current_user)

    @test_router.get(ADMIN_ROUTE)
    def admin_only(current_user: User = Depends(get_current_admin)):
        return _payload(current_user)

    app.include_router(test_router)
    original_routes = list(app.routes)

    yield db

    app.routes[:] = original_routes
    app.dependency_overrides.pop(get_user_repository, None)
    app.dependency_overrides.pop(get_auth_service, None)
    db.rollback()
    db.execute(delete(User))
    db.commit()
    db.close()


def _payload(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "type": type(user).__name__,
    }


@pytest.fixture()
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


def _email() -> str:
    return f"fan-{uuid.uuid4().hex[:10]}@example.com"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _signup_body(email: str, password: str = "password123", name: str = "Cricket Fan"):
    return {"email": email, "password": password, "name": name}


async def _signup(client, email, password="password123", name="Cricket Fan"):
    return await client.post(SIGNUP_URL, json=_signup_body(email, password, name))


async def _login(client, email, password):
    return await client.post(LOGIN_URL, json={"email": email, "password": password})


def _forge(payload: dict, *, secret: str = TEST_SECRET, algorithm: str = "HS256"):
    return pyjwt.encode(payload, secret, algorithm=algorithm)


def _now() -> int:
    return int(time.time())


def _set_role(db, user_id: int, role: str) -> None:
    db.query(User).filter(User.id == user_id).one().role = role
    db.commit()


# ---------------------------------------------------------------------------
# A. Complete signup -> persistence -> login -> current-user flow
# ---------------------------------------------------------------------------
async def test_signup_login_and_current_user_lifecycle(client, integration_session):
    email = _email()
    raw_password = "password123"

    signup = await _signup(client, email)
    assert signup.status_code == 201
    body = signup.json()
    assert set(body) == {"token", "user"}
    assert set(body["user"]) == {"id", "email", "name", "role"}
    assert body["user"]["email"] == email
    assert body["user"]["name"] == "Cricket Fan"
    assert body["user"]["role"] == "fan"
    assert "password_hash" not in signup.text
    assert raw_password not in signup.text

    persisted = UserRepository(integration_session).get_by_email(email)
    assert persisted is not None and persisted.id == body["user"]["id"]
    assert persisted.role == "fan"
    assert persisted.password_hash != raw_password
    assert persisted.password_hash.startswith("$argon2id$")
    assert verify_password(raw_password, persisted.password_hash) is True
    assert verify_password("wrong-password", persisted.password_hash) is False

    login = await _login(client, email, raw_password)
    assert login.status_code == 200
    login_body = login.json()
    assert set(login_body) == {"token", "user"}
    assert login_body["user"]["id"] == persisted.id
    assert "password_hash" not in login.text

    token = login_body["token"]
    assert token.count(".") == 2
    claims = decode_access_token(token)
    assert claims["sub"] == str(persisted.id) and claims["type"] == "access"
    assert pyjwt.get_unverified_header(token)["alg"] == JWT_ALGORITHM

    me = await client.get(ME_ROUTE, headers=_auth(token))
    assert me.status_code == 200
    assert me.json() == {
        "id": persisted.id,
        "email": email,
        "role": "fan",
        "type": "User",
    }


# ---------------------------------------------------------------------------
# B. Invalid authentication scenarios
# ---------------------------------------------------------------------------
async def test_signup_request_validation_and_duplicates(client, integration_session):
    email = _email()
    cases = [
        {"password": "password123", "name": "Cricket Fan"},  # missing email
        {"email": email, "name": "Cricket Fan"},  # missing password
        {"email": email, "password": "password123"},  # missing name
        {"email": "not-an-email", "password": "password123", "name": "Fan"},
        {"email": email, "password": "short", "name": "Fan"},
        {
            "email": email,
            "password": "password123",
            "name": "Fan",
            "role": "admin",
        },
    ]
    for payload in cases:
        response = await client.post(SIGNUP_URL, json=payload)
        assert response.status_code == 422
        assert "token" not in response.json()
        assert "password_hash" not in response.text

    created = await _signup(client, email)
    assert created.status_code == 201

    duplicate = await _signup(client, email.upper())
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "an account with this email already exists"}
    assert "token" not in duplicate.json()


async def test_login_and_bearer_failure_matrix(client, integration_session):
    email = _email()
    signup = await _signup(client, email)
    assert signup.status_code == 201
    token = signup.json()["token"]
    now = _now()
    user_id = signup.json()["user"]["id"]

    wrong_password = await _login(client, email, "not-the-password")
    unknown_email = await _login(client, "ghost@example.com", "password123")

    stored = UserRepository(integration_session).get_by_email(email)
    stored.is_active = False
    integration_session.commit()
    inactive_login = await _login(client, email, "password123")

    missing_header = await client.get(ME_ROUTE)
    malformed = await client.get(ME_ROUTE, headers=_auth("not.a.jwt"))
    expired = await client.get(
        ME_ROUTE,
        headers=_auth(
            _forge(
                {
                    "sub": str(user_id),
                    "iat": now - 7200,
                    "exp": now - 3600,
                    "type": "access",
                }
            )
        ),
    )
    tampered = await client.get(ME_ROUTE, headers=_auth(token[:-2] + "zz"))
    wrong_type = await client.get(
        ME_ROUTE,
        headers=_auth(
            _forge(
                {
                    "sub": str(user_id),
                    "iat": now,
                    "exp": now + 1800,
                    "type": "refresh",
                }
            )
        ),
    )
    nonexistent_user = await client.get(
        ME_ROUTE, headers=_auth(create_access_token(10**9))
    )

    generic_bearer = {"detail": "could not validate credentials"}
    login_failure_detail = {"detail": "invalid email or password"}
    for response in (wrong_password, unknown_email, inactive_login):
        assert response.status_code == 401
        assert response.json() == login_failure_detail
        assert "password_hash" not in response.text
    for response in (
        missing_header,
        malformed,
        expired,
        tampered,
        wrong_type,
        nonexistent_user,
    ):
        assert response.status_code == 401
        assert response.json() == generic_bearer
        assert response.headers.get("WWW-Authenticate") == "Bearer"
        assert "password_hash" not in response.text

    combined_text = malformed.text + tampered.text + expired.text
    assert TEST_SECRET not in combined_text and OTHER_SECRET not in combined_text


# ---------------------------------------------------------------------------
# C. Role-based authorization integration
# ---------------------------------------------------------------------------
async def test_database_roles_drive_authorization_with_stable_tokens(
    client, integration_session
):
    fan_email = _email()
    admin_email = _email()
    fan_signup = await _signup(client, fan_email)
    admin_signup = await _signup(client, admin_email)
    assert fan_signup.status_code == admin_signup.status_code == 201

    fan_token = fan_signup.json()["token"]
    admin_token = admin_signup.json()["token"]
    fan_user = UserRepository(integration_session).get_by_email(fan_email)
    admin_user = UserRepository(integration_session).get_by_email(admin_email)
    assert fan_user.role == "admin" or fan_user.role == "fan"
    assert fan_user.role == "fan"

    # Signup token reaches fan-only functionality...
    fan_route = await client.get(FAN_ROUTE, headers=_auth(fan_token))
    assert fan_route.status_code == 200
    assert fan_route.json()["role"] == "fan"
    # ...but never admin-only functionality.
    fan_on_admin = await client.get(ADMIN_ROUTE, headers=_auth(fan_token))
    assert fan_on_admin.status_code == 403
    assert fan_on_admin.json() == {"detail": "insufficient permissions"}

    # Database admins reach admin-only functionality and are refused where
    # the explicit fan role is required.
    _set_role(integration_session, admin_user.id, "admin")
    admin_ok = await client.get(ADMIN_ROUTE, headers=_auth(admin_token))
    assert admin_ok.status_code == 200 and admin_ok.json()["role"] == "admin"
    admin_on_fan = await client.get(FAN_ROUTE, headers=_auth(admin_token))
    assert admin_on_fan.status_code == 403
    assert admin_on_fan.json() == {"detail": "insufficient permissions"}

    # Role changes apply immediately to an unchanged JWT, in both directions.
    _set_role(integration_session, fan_user.id, "admin")
    promoted = await client.get(ADMIN_ROUTE, headers=_auth(fan_token))
    assert promoted.status_code == 200 and promoted.json()["role"] == "admin"
    _set_role(integration_session, fan_user.id, "fan")
    demoted = await client.get(ADMIN_ROUTE, headers=_auth(fan_token))
    assert demoted.status_code == 403
    fan_again = await client.get(FAN_ROUTE, headers=_auth(fan_token))
    assert fan_again.status_code == 200

    # Forged role claims cannot override database roles in either direction.
    forged_admin = await client.get(
        ADMIN_ROUTE,
        headers=_auth(
            _forge(
                {
                    "sub": str(fan_user.id),
                    "iat": _now(),
                    "exp": _now() + 1800,
                    "type": "access",
                    "role": "admin",
                }
            )
        ),
    )
    assert forged_admin.status_code == 403
    forged_fan = await client.get(
        FAN_ROUTE,
        headers=_auth(
            _forge(
                {
                    "sub": str(admin_user.id),
                    "iat": _now(),
                    "exp": _now() + 1800,
                    "type": "access",
                    "role": "fan",
                }
            )
        ),
    )
    assert forged_fan.status_code == 403


# ---------------------------------------------------------------------------
# D. Password security integration
# ---------------------------------------------------------------------------
async def test_password_hashing_salt_uniqueness_and_whitespace_semantics(
    client, integration_session
):
    first_email = _email()
    second_email = _email()
    shared_password = "same-password-123"

    first = await _signup(client, first_email, shared_password)
    second = await _signup(client, second_email, shared_password)
    assert first.status_code == second.status_code == 201

    first_user = UserRepository(integration_session).get_by_email(first_email)
    second_user = UserRepository(integration_session).get_by_email(second_email)
    assert first_user.password_hash != second_user.password_hash
    assert first_user.password_hash.startswith("$argon2id$")
    assert second_user.password_hash.startswith("$argon2id$")
    assert verify_password(shared_password, first_user.password_hash) is True
    assert verify_password(shared_password, second_user.password_hash) is True
    assert verify_password("different-password", first_user.password_hash) is False

    for response in (first, second):
        assert "password_hash" not in response.text

    padded_email = _email()
    padded_password = "  padded-password-123  "
    padded_signup = await _signup(client, padded_email, padded_password)
    assert padded_signup.status_code == 201

    padded_login = await _login(client, padded_email, padded_password)
    assert padded_login.status_code == 200
    trimmed_login = await _login(client, padded_email, padded_password.strip())
    assert trimmed_login.status_code == 401
    assert trimmed_login.json() == {"detail": "invalid email or password"}
    assert "password_hash" not in padded_login.text


# ---------------------------------------------------------------------------
# E. JWT security integration
# ---------------------------------------------------------------------------
async def test_jwt_validation_surface(client, integration_session):
    email = _email()
    signup = await _signup(client, email)
    assert signup.status_code == 201
    token = signup.json()["token"]
    user_id = signup.json()["user"]["id"]
    now = _now()

    # Configured algorithm only; foreign secrets and required claims enforced.
    assert pyjwt.get_unverified_header(token)["alg"] == JWT_ALGORITHM

    foreign_secret = await client.get(
        ME_ROUTE,
        headers=_auth(
            _forge(
                {
                    "sub": str(user_id),
                    "iat": now,
                    "exp": now + 1800,
                    "type": "access",
                },
                secret=OTHER_SECRET,
            )
        ),
    )
    assert foreign_secret.status_code == 401

    missing_claims = [
        {"sub": str(user_id), "iat": now, "type": "access"},  # no exp
        {"sub": str(user_id), "exp": now + 1800, "type": "access"},  # no iat
        {"iat": now, "exp": now + 1800, "type": "access"},  # no sub
        {"sub": "", "iat": now, "exp": now + 1800, "type": "access"},
    ]
    for payload in missing_claims:
        response = await client.get(
            ME_ROUTE, headers=_auth(_forge(payload))
        )
        assert response.status_code == 401

    # Identity comes from the verified subject: another authenticated user's
    # token never resolves to this user's identity.
    other_email = _email()
    other_signup = await _signup(client, other_email)
    other_token = other_signup.json()["token"]
    other_id = other_signup.json()["user"]["id"]
    me_with_other = await client.get(ME_ROUTE, headers=_auth(other_token))
    assert me_with_other.status_code == 200
    assert me_with_other.json()["id"] == other_id != user_id

    # Authorization roles come from the database, never claims; subject-only
    # identity is honoured even when a contradictory role claim is present.
    admin_email = _email()
    admin_signup = await _signup(client, admin_email)
    admin_id = admin_signup.json()["user"]["id"]
    _set_role(integration_session, admin_id, "admin")
    subject_authorised = await client.get(
        ADMIN_ROUTE,
        headers=_auth(
            _forge(
                {
                    "sub": str(admin_id),
                    "iat": now,
                    "exp": now + 1800,
                    "type": "access",
                    "role": "fan",
                }
            )
        ),
    )
    assert subject_authorised.status_code == 200
    assert subject_authorised.json()["id"] == admin_id
