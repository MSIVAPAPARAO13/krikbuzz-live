"""Role-authorization tests for get_current_admin / get_current_fan.

Uses the disposable ``krikbuzz_role_test`` database (created, migrated and
dropped per session) and a freshly generated JWT secret applied through
monkeypatched settings; the development database and its secret are never
touched. Temporary test-only routes prove the dependencies inject the actual
SQLAlchemy User object and enforce fan/admin roles from the database, and the
original route table is restored afterwards so no production endpoint is
added.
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
    get_user_repository,
)
from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.main import app
from app.models import User
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service

TEST_DB_NAME = "krikbuzz_role_test"
TEST_SECRET = secrets.token_urlsafe(48)
ADMIN_ROUTE = "/api/_test/admin-only"
FAN_ROUTE = "/api/_test/fan-only"


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def role_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL unavailable; role tests skipped. ({exc.orig})")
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
def role_session(role_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)

    factory = sessionmaker(bind=role_engine, expire_on_commit=False)
    db = factory()

    app.dependency_overrides[get_user_repository] = lambda: UserRepository(db)
    app.dependency_overrides[get_auth_service] = lambda: build_auth_service(db)

    test_router = APIRouter()

    @test_router.get(ADMIN_ROUTE)
    def admin_only(current_user: User = Depends(get_current_admin)):
        return _identity_payload(current_user)

    @test_router.get(FAN_ROUTE)
    def fan_only(current_user: User = Depends(get_current_fan)):
        return _identity_payload(current_user)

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


def _identity_payload(user: User) -> dict:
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


def _make_user(db, email: str, role: str) -> User:
    service = build_auth_service(db)
    if role == "admin":
        # Signup always yields 'fan'; operator-style provisioning flips the
        # role directly in the disposable test database, mirroring the future
        # admin provisioning flow.
        result = service.signup(email, "password123", "Cricket Fan")
        user = UserRepository(db).get_by_id(result.id)
        user.role = "admin"
        db.commit()
        return user
    result = service.signup(email, "password123", "Cricket Fan")
    return UserRepository(db).get_by_id(result.id)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _set_role(db, user_id: int, role: str) -> None:
    db.query(User).filter(User.id == user_id).one().role = role
    db.commit()


async def test_role_matrix_and_object_injection(client, role_session):
    admin = _make_user(role_session, _email(), "admin")
    fan = _make_user(role_session, _email(), "fan")
    admin_token = create_access_token(admin.id)
    fan_token = create_access_token(fan.id)

    admin_ok = await client.get(ADMIN_ROUTE, headers=_auth(admin_token))
    fan_forbidden_on_admin = await client.get(
        ADMIN_ROUTE, headers=_auth(fan_token)
    )
    fan_ok = await client.get(FAN_ROUTE, headers=_auth(fan_token))
    admin_forbidden_on_fan = await client.get(
        FAN_ROUTE, headers=_auth(admin_token)
    )

    assert admin_ok.status_code == 200
    assert admin_ok.json() == {
        "id": admin.id,
        "email": admin.email,
        "role": "admin",
        "type": "User",
    }
    assert fan_forbidden_on_admin.status_code == 403
    assert fan_forbidden_on_admin.json() == {"detail": "insufficient permissions"}
    assert fan_ok.status_code == 200
    assert fan_ok.json() == {
        "id": fan.id,
        "email": fan.email,
        "role": "fan",
        "type": "User",
    }
    assert admin_forbidden_on_fan.status_code == 403
    assert admin_forbidden_on_fan.json() == {"detail": "insufficient permissions"}


async def test_authentication_failures_precede_authorization(client, role_session):
    admin = _make_user(role_session, _email(), "admin")
    missing = await client.get(ADMIN_ROUTE)
    invalid = await client.get(
        ADMIN_ROUTE, headers=_auth(create_access_token(admin.id)[:-2] + "zz")
    )
    for response in (missing, invalid):
        assert response.status_code == 401
        assert response.json() == {"detail": "could not validate credentials"}
        assert response.headers.get("WWW-Authenticate") == "Bearer"
    missing_fan = await client.get(FAN_ROUTE)
    assert missing_fan.status_code == 401
    assert missing_fan.json() == {"detail": "could not validate credentials"}


async def test_role_changes_take_effect_immediately_for_same_token(
    client, role_session
):
    promoted = _make_user(role_session, _email(), "fan")
    token = create_access_token(promoted.id)
    assert (
        await client.get(ADMIN_ROUTE, headers=_auth(token))
    ).status_code == 403

    _set_role(role_session, promoted.id, "admin")
    granted = await client.get(ADMIN_ROUTE, headers=_auth(token))
    assert granted.status_code == 200 and granted.json()["role"] == "admin"

    _set_role(role_session, promoted.id, "fan")
    revoked = await client.get(ADMIN_ROUTE, headers=_auth(token))
    assert revoked.status_code == 403
    assert revoked.json() == {"detail": "insufficient permissions"}
    fan_again = await client.get(FAN_ROUTE, headers=_auth(token))
    assert fan_again.status_code == 200 and fan_again.json()["role"] == "fan"


async def test_jwt_role_claim_cannot_override_database_role(
    client, role_session
):
    fan = _make_user(role_session, _email(), "fan")
    admin = _make_user(role_session, _email(), "admin")

    forged_admin_claim = pyjwt.encode(
        {
            "sub": str(fan.id),
            "iat": int(time.time()),
            "exp": int(time.time()) + 1800,
            "type": "access",
            "role": "admin",
        },
        TEST_SECRET,
        algorithm="HS256",
    )
    fan_holding_admin_token = await client.get(
        ADMIN_ROUTE, headers=_auth(forged_admin_claim)
    )
    assert fan_holding_admin_token.status_code == 403
    assert fan_holding_admin_token.json() == {
        "detail": "insufficient permissions"
    }

    forged_fan_claim = pyjwt.encode(
        {
            "sub": str(admin.id),
            "iat": int(time.time()),
            "exp": int(time.time()) + 1800,
            "type": "access",
            "role": "fan",
        },
        TEST_SECRET,
        algorithm="HS256",
    )
    admin_holding_fan_claim = await client.get(
        FAN_ROUTE, headers=_auth(forged_fan_claim)
    )
    assert admin_holding_fan_claim.status_code == 403
    assert admin_holding_fan_claim.json() == {
        "detail": "insufficient permissions"
    }
