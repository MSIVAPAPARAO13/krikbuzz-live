"""Tests for the get_current_user authentication dependency.

Uses the disposable ``krikbuzz_current_user_test`` database (created,
migrated and dropped per session) and a freshly generated JWT secret applied
through monkeypatched settings; the development database and its secret are
never touched. A temporary test-only router proves FastAPI injects the
authenticated user into protected endpoints, and it is removed afterwards so
no production surface is added.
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

from app.api.deps import get_auth_service, get_current_user, get_user_repository
from app.core.config import get_settings
from app.core.jwt import JWT_ALGORITHM, create_access_token
from app.main import app
from app.models import User
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service

TEST_DB_NAME = "krikbuzz_current_user_test"
TEST_SECRET = secrets.token_urlsafe(48)
OTHER_SECRET = secrets.token_urlsafe(48)
TEST_ROUTE = "/api/_test/current-user"


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def cu_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL unavailable; current-user tests skipped. ({exc.orig})")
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
def cu_session(cu_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)

    factory = sessionmaker(bind=cu_engine, expire_on_commit=False)
    db = factory()

    # Point every relevant provider at the disposable database session.
    app.dependency_overrides[get_user_repository] = lambda: UserRepository(db)
    app.dependency_overrides[get_auth_service] = lambda: build_auth_service(db)

    # Temporary protected endpoint used only to prove dependency injection.
    test_router = APIRouter()

    @test_router.get(TEST_ROUTE)
    def protected(current_user: User = Depends(get_current_user)):
        return {
            "id": current_user.id,
            "email": current_user.email,
            "role": current_user.role,
            "type": type(current_user).__name__,
        }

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


@pytest.fixture()
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


def _email() -> str:
    return f"fan-{uuid.uuid4().hex[:10]}@example.com"


def _signup_user(db, email: str) -> User:
    result = build_auth_service(db).signup(email, "password123", "Cricket Fan")
    return UserRepository(db).get_by_id(result.id)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _forge(payload: dict, *, secret: str = TEST_SECRET, algorithm: str = "HS256"):
    return pyjwt.encode(payload, secret, algorithm=algorithm)


# ------------------------------------------------------------- valid tokens
async def test_valid_bearer_token_returns_correct_database_user(client, cu_session):
    user = _signup_user(cu_session, _email())
    response = await client.get(TEST_ROUTE, headers=_auth(create_access_token(user.id)))
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == user.id
    assert body["email"] == user.email
    assert body["type"] == "User"


async def test_separate_tokens_resolve_to_their_respective_users(client, cu_session):
    first = _signup_user(cu_session, _email())
    second = _signup_user(cu_session, _email())
    first_response = await client.get(
        TEST_ROUTE, headers=_auth(create_access_token(first.id))
    )
    second_response = await client.get(
        TEST_ROUTE, headers=_auth(create_access_token(second.id))
    )
    assert first_response.status_code == second_response.status_code == 200
    assert first_response.json()["id"] == first.id
    assert second_response.json()["id"] == second.id
    assert first_response.json()["email"] != second_response.json()["email"]


async def test_valid_token_survives_role_change(client, cu_session):
    user = _signup_user(cu_session, _email())
    token = create_access_token(user.id)
    first = await client.get(TEST_ROUTE, headers=_auth(token))
    assert first.status_code == 200 and first.json()["role"] == "fan"

    cu_session.query(User).filter(User.id == user.id).one().role = "admin"
    cu_session.commit()
    second = await client.get(TEST_ROUTE, headers=_auth(token))
    assert second.status_code == 200
    assert second.json()["id"] == user.id and second.json()["role"] == "admin"


# ----------------------------------------------------------- invalid tokens
async def test_all_authentication_failures_share_generic_401(client, cu_session):
    user = _signup_user(cu_session, _email())
    valid = create_access_token(user.id)
    missing_id = 10**9
    now = int(time.time())

    cases = {
        "missing-header": (None, None),
        "wrong-scheme": ({"Authorization": f"Basic {valid}"}, None),
        "empty-credentials": ({"Authorization": "Bearer "}, None),
        "malformed-token": (_auth(valid.replace(".", "x") + "junk"), None),
        "expired-token": (
            _auth(
                _forge(
                    {
                        "sub": str(user.id),
                        "iat": now - 7200,
                        "exp": now - 3600,
                        "type": "access",
                    }
                )
            ),
            None,
        ),
        "tampered-token": (_auth(valid[:-2] + "zz"), None),
        "foreign-secret-token": (
            _auth(
                _forge(
                    {
                        "sub": str(user.id),
                        "iat": now,
                        "exp": now + 1800,
                        "type": "access",
                    },
                    secret=OTHER_SECRET,
                )
            ),
            None,
        ),
        "wrong-token-type": (
            _auth(
                _forge(
                    {
                        "sub": str(user.id),
                        "iat": now,
                        "exp": now + 1800,
                        "type": "refresh",
                    }
                )
            ),
            None,
        ),
        "nonexistent-user": (_auth(create_access_token(missing_id)), None),
        "invalid-subject": (
            _auth(
                _forge(
                    {
                        "sub": "not-a-number",
                        "iat": now,
                        "exp": now + 1800,
                        "type": "access",
                    }
                )
            ),
            None,
        ),
        "empty-subject": (
            _auth(
                _forge(
                    {"sub": "", "iat": now, "exp": now + 1800, "type": "access"}
                )
            ),
            None,
        ),
    }

    shared_detail = {"detail": "could not validate credentials"}
    shared_bodies = set()
    for name, (headers, _) in cases.items():
        response = await client.get(TEST_ROUTE, headers=headers)
        assert response.status_code == 401, name
        assert response.json() == shared_detail, name
        assert response.headers.get("WWW-Authenticate") == "Bearer", name
        shared_bodies.add(response.text)
    assert len(shared_bodies) == 1

    all_text = "".join(
        [repr(headers) for headers, _ in cases.values()]
    ) + shared_detail["detail"]
    assert TEST_SECRET not in all_text and OTHER_SECRET not in all_text
    assert "password_hash" not in shared_detail["detail"]
    assert JWT_ALGORITHM not in shared_detail["detail"]


async def test_inactive_user_returns_generic_401(client, cu_session):
    user = _signup_user(cu_session, _email())
    token = create_access_token(user.id)
    cu_session.query(User).filter(User.id == user.id).one().is_active = False
    cu_session.commit()
    response = await client.get(TEST_ROUTE, headers=_auth(token))
    assert response.status_code == 401
    assert response.json() == {"detail": "could not validate credentials"}
    assert response.headers.get("WWW-Authenticate") == "Bearer"
    assert "password_hash" not in response.text


# ----------------------------------------------------- regression assertions
async def test_signup_login_and_health_remain_unchanged(client, cu_session):
    email = _email()
    signup = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "password123", "name": "Cricket Fan"},
    )
    login = await client.post(
        "/api/auth/login", json={"email": email, "password": "password123"}
    )
    health = await client.get("/api/health")
    assert signup.status_code == 201 and "token" in signup.json()
    assert login.status_code == 200 and set(login.json()) == {"token", "user"}
    assert health.status_code == 200 and health.json() == {"status": "ok"}
