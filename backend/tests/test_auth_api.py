"""HTTP tests for POST /api/auth/signup and POST /api/auth/login.

Runs against the dedicated disposable ``krikbuzz_api_test`` database through
a dependency override for the auth service; the development database is never
touched. JWT signing uses a freshly generated test secret injected into the
cached settings object, never a real credential.
"""

import os
import secrets
import uuid
from datetime import datetime, timezone

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import create_engine, delete, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_auth_service
from app.core.config import get_settings
from app.core.jwt import TokenValidationError, decode_access_token
from app.main import app
from app.models import User
from app.services.auth_service import build_auth_service

TEST_DB_NAME = "krikbuzz_api_test"
SIGNUP_URL = "/api/auth/signup"
LOGIN_URL = "/api/auth/login"

TEST_JWT_SECRET = secrets.token_urlsafe(48)


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def api_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL unavailable; auth API tests skipped. ({exc.orig})")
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
def api_session(api_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_JWT_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)

    factory = sessionmaker(bind=api_engine, expire_on_commit=False)
    db = factory()
    app.dependency_overrides[get_auth_service] = lambda: build_auth_service(db)
    yield db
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


async def _signup(client, email: str, password: str = "password123", name: str = "Cricket Fan"):
    return await client.post(
        SIGNUP_URL,
        json={"email": email, "password": password, "name": name},
    )


async def _login(client, email: str, password: str):
    return await client.post(LOGIN_URL, json={"email": email, "password": password})


# ------------------------------------------------------------------- success
async def test_signup_returns_201_token_and_safe_user(client, api_session):
    email = _email()
    response = await _signup(client, email)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"token", "user"}
    assert set(body["user"]) == {"id", "email", "name", "role"}
    assert body["user"]["email"] == email
    assert body["user"]["name"] == "Cricket Fan"
    assert body["user"]["role"] == "fan"
    assert body["user"]["id"] > 0
    assert "password_hash" not in response.text
    claims = decode_access_token(body["token"])
    assert claims["sub"] == str(body["user"]["id"]) and claims["type"] == "access"


async def test_login_returns_200_token_and_safe_user(client, api_session):
    email = _email()
    await _signup(client, email)
    response = await _login(client, email, "password123")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"token", "user"}
    assert set(body["user"]) == {"id", "email", "name", "role"}
    assert body["user"]["email"] == email
    assert "password_hash" not in response.text
    claims = decode_access_token(body["token"])
    assert claims["sub"] == str(body["user"]["id"])


# ------------------------------------------------------------------ failures
async def test_duplicate_email_returns_409(client, api_session):
    email = _email()
    await _signup(client, email)
    duplicate = await _signup(client, email.upper(), "another-pass-1")
    assert duplicate.status_code == 409
    assert duplicate.json() == {
        "detail": "an account with this email already exists"
    }
    assert "token" not in duplicate.json()


async def test_failed_authentication_variants_share_401_body(client, api_session):
    email = _email()
    await _signup(client, email)

    wrong_password = await _login(client, email, "not-the-password")
    unknown_email = await _login(client, "ghost@example.com", "password123")

    stored = api_session.query(User).filter(User.email == email).one()
    stored.is_active = False
    api_session.commit()
    inactive = await _login(client, email, "password123")

    assert wrong_password.status_code == unknown_email.status_code == inactive.status_code == 401
    expected = {"detail": "invalid email or password"}
    assert wrong_password.json() == unknown_email.json() == inactive.json() == expected
    assert "token" not in wrong_password.json()
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_password.json().get("token") or "invalid.token.value")


async def test_invalid_request_bodies_return_422(client, api_session):
    missing_password = await client.post(
        SIGNUP_URL, json={"email": _email(), "name": "Cricket Fan"}
    )
    role_smuggling = await client.post(
        SIGNUP_URL,
        json={
            "email": _email(),
            "password": "password123",
            "name": "Cricket Fan",
            "role": "admin",
        },
    )
    bad_login = await client.post(LOGIN_URL, json={"email": "not-an-email"})
    for response in (missing_password, role_smuggling, bad_login):
        assert response.status_code == 422
        assert "token" not in response.json()


async def test_weak_jwt_configuration_yields_safe_500(client, api_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "jwt_secret_key", None)
    response = await _signup(client, _email())
    assert response.status_code == 500
    assert response.json() == {"detail": "authentication is temporarily unavailable"}
    assert TEST_JWT_SECRET not in response.text
    assert "Traceback" not in response.text
    assert "token" not in response.json()
