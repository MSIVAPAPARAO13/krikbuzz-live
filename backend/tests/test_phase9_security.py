"""Phase 9 security hardening tests: Ask Match rate limit, admin CLI, and security headers."""

from __future__ import annotations

import asyncio
import os
import secrets
import uuid

import pytest
import redis.asyncio as aioredis
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.core.security import verify_password
from app.db.session import get_db
from app.main import create_app
from app.models import User
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service
from app.services.errors import DuplicateEmailError
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.team_service import build_team_service
from create_admin import run_create_admin

TEST_DB_NAME = "krikbuzz_phase9_security_test"
TEST_SECRET = secrets.token_urlsafe(48)


class _FakeAskProvider:
    def __init__(self):
        self.calls = 0

    async def generate_text(self, **kwargs):
        self.calls += 1
        return "Coastal Cyclones are playing Desert Dynamos."

    async def generate_json(self, **kwargs):
        return {"decision": "allowed"}


@pytest.fixture(scope="session")
def p9_engine():
    admin = create_engine(
        make_url(get_settings().effective_database_url()).set(database="postgres"),
        isolation_level="AUTOCOMMIT",
    )
    try:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
            conn.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"PostgreSQL unavailable ({exc.orig})")

    async def _ping():
        r = aioredis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            await r.ping()
        finally:
            await r.aclose()

    try:
        asyncio.run(_ping())
    except Exception as exc:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
        admin.dispose()
        pytest.skip(f"Redis unavailable ({exc})")

    url = make_url(get_settings().effective_database_url()).set(database=TEST_DB_NAME).render_as_string(hide_password=False)
    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = url
    engine = create_engine(url)
    try:
        command.upgrade(Config("alembic.ini"), "head")
        yield engine
    finally:
        engine.dispose()
        os.environ.pop("KRIKBUZZ_MIGRATION_DATABASE_URL", None)
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture()
def p9_factory(p9_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "ask_rate_limit_max_requests", 3)
    monkeypatch.setattr(settings, "ask_rate_limit_window_seconds", 10)
    monkeypatch.setattr(settings, "trusted_proxy_ips", [])
    return sessionmaker(bind=p9_engine, expire_on_commit=False)


def _seed_match(factory):
    db = factory()
    try:
        tag = uuid.uuid4().hex[:8]
        ta = build_team_service(db).create_team(name=f"TA {tag}", short_name=f"A{tag[:6]}")
        tb = build_team_service(db).create_team(name=f"TB {tag}", short_name=f"B{tag[:6]}")
        match = build_match_service(db).create_match(
            external_code=f"p9-{tag}",
            match_format="T20",
            team_a_id=ta.id,
            team_b_id=tb.id,
        )
        build_innings_service(db).create_innings(
            match_id=match.id, batting_team_id=ta.id, bowling_team_id=tb.id
        )
        return match.external_code
    finally:
        db.close()


def _build_app(factory, provider):
    app = create_app()
    app.state.db_session_factory = factory
    app.state.ai_provider = provider
    app.state.commentary_worker = None

    def _override_db():
        db = factory()
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    return app


async def _clear_ask_keys(pattern: str = "krikbuzz:ratelimit:ask:*"):
    r = aioredis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        keys = [k async for k in r.scan_iter(match=pattern)]
        if keys:
            await r.delete(*keys)
    finally:
        await r.aclose()


# ================================================================ 3A: Ask Match Rate Limiting
async def test_ask_match_rate_limit_unauthenticated_and_trusted_proxy(p9_factory, monkeypatch):
    await _clear_ask_keys()
    code = _seed_match(p9_factory)
    provider = _FakeAskProvider()
    app = _build_app(p9_factory, provider)

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Untrusted X-Forwarded-For must be ignored (all count against peer IP 127.0.0.1)
            for idx in range(3):
                resp = await client.post(
                    f"/api/matches/{code}/ask",
                    json={"question": "What is the current score?"},
                    headers={"X-Forwarded-For": f"198.51.100.{idx + 1}"},
                )
                assert resp.status_code == 200

            blocked = await client.post(
                f"/api/matches/{code}/ask",
                json={"question": "What is the current score?"},
                headers={"X-Forwarded-For": "198.51.100.99"},
            )
            assert blocked.status_code == 429
            assert int(blocked.headers["retry-after"]) >= 1
            assert provider.calls == 3  # Never called Gemini on 429

            # When proxy 127.0.0.1 IS trusted, distinct client XFF IP gets its own bucket
            monkeypatch.setattr(get_settings(), "trusted_proxy_ips", ["127.0.0.1"])
            ok_xff = await client.post(
                f"/api/matches/{code}/ask",
                json={"question": "What is the current score?"},
                headers={"X-Forwarded-For": "203.0.113.42"},
            )
            assert ok_xff.status_code == 200
            # Unsupported question still works cleanly
            unsup = await client.post(
                f"/api/matches/{code}/ask",
                json={"question": "What is the weather tomorrow?"},
                headers={"X-Forwarded-For": "203.0.113.42"},
            )
            assert unsup.status_code == 200
            assert "not available" in unsup.json()["answer"].lower()


async def test_ask_match_rate_limit_authenticated_user_and_concurrent(p9_factory):
    await _clear_ask_keys()
    code = _seed_match(p9_factory)
    provider = _FakeAskProvider()
    app = _build_app(p9_factory, provider)

    db = p9_factory()
    try:
        u = build_auth_service(db).signup(
            f"ask_{uuid.uuid4().hex[:8]}@example.com", "AskPass1234", "Ask Fan"
        )
        headers = {"Authorization": f"Bearer {create_access_token(u.id)}"}
    finally:
        db.close()

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            responses = await asyncio.gather(
                *[
                    client.post(
                        f"/api/matches/{code}/ask",
                        json={"question": "What is the score?"},
                        headers=headers,
                    )
                    for _ in range(5)
                ]
            )
            codes = sorted(r.status_code for r in responses)
            assert codes == [200, 200, 200, 429, 429]
            assert provider.calls == 3


async def test_ask_match_fails_closed_when_redis_unavailable(p9_factory):
    code = _seed_match(p9_factory)
    provider = _FakeAskProvider()
    app = _build_app(p9_factory, provider)

    async with app.router.lifespan_context(app):
        class _BrokenRedis:
            async def eval(self, *args, **kwargs):
                raise ConnectionError("Redis offline")

            async def aclose(self):
                return None

        app.state.redis_manager._client = _BrokenRedis()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                f"/api/matches/{code}/ask",
                json={"question": "What is the current score?"},
            )
            assert resp.status_code == 503
            assert provider.calls == 0


# ================================================================ 3B: Secure Admin Provisioning
def test_create_admin_cli_provisions_admin_safely_and_refuses_duplicates(p9_factory):
    db = p9_factory()
    try:
        email = f"  Admin_{uuid.uuid4().hex[:8]}@Example.com  "
        secret_pw = "AdminSecurePass!99"
        prompts = iter([secret_pw, secret_pw])
        created = run_create_admin(
            db,
            email=email,
            name="  Chief Scorer  ",
            password_reader=lambda _p: next(prompts),
        )
        assert created.role == "admin"
        assert created.email == email.strip().lower()
        assert created.display_name == "Chief Scorer"

        # Stored password uses Argon2id and authenticates via AuthService.login
        row = UserRepository(db).get_by_id(created.id)
        assert row is not None
        assert row.password_hash.startswith("$argon2id$")
        assert verify_password(secret_pw, row.password_hash)

        logged_in = build_auth_service(db).login(email, secret_pw)
        assert logged_in.role == "admin"

        # Duplicate admin or existing fan email must be refused without promotion
        with pytest.raises(DuplicateEmailError):
            run_create_admin(
                db,
                email=created.email,
                name="Another Admin",
                password_reader=lambda _p: secret_pw,
            )

        fan_email = f"fan_{uuid.uuid4().hex[:8]}@example.com"
        fan = build_auth_service(db).signup(fan_email, "FanPass1234", "Fan User")
        with pytest.raises(DuplicateEmailError):
            run_create_admin(
                db,
                email=fan_email,
                name="Promoted?",
                password_reader=lambda _p: secret_pw,
            )
        db.expire_all()
        assert UserRepository(db).get_by_id(fan.id).role == "fan"

        # Mismatched password confirmation rejected cleanly
        mismatch = iter(["PassOne123!", "PassTwo123!"])
        with pytest.raises(ValueError, match="do not match"):
            run_create_admin(
                db,
                email=f"other_{uuid.uuid4().hex[:8]}@example.com",
                name="Other",
                password_reader=lambda _p: next(mismatch),
            )
    finally:
        db.close()


# ================================================================ 3C: HTTP Security Headers
async def test_security_headers_dev_http_vs_prod_https(p9_factory, monkeypatch):
    app = _build_app(p9_factory, _FakeAskProvider())
    settings = get_settings()

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
            # Development HTTP: strict baseline headers, NO HSTS
            monkeypatch.setattr(settings, "environment", "development")
            r_dev = await http_client.get("/api/health")
            assert r_dev.status_code == 200
            assert r_dev.headers["x-content-type-options"] == "nosniff"
            assert r_dev.headers["x-frame-options"] == "DENY"
            assert r_dev.headers["referrer-policy"] == "strict-origin-when-cross-origin"
            assert "camera=()" in r_dev.headers["permissions-policy"]
            assert r_dev.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
            assert "strict-transport-security" not in r_dev.headers

            # Production plain HTTP without trusted proxy HTTPS -> still NO HSTS
            monkeypatch.setattr(settings, "environment", "production")
            r_prod_http = await http_client.get(
                "/api/health", headers={"X-Forwarded-Proto": "https"}
            )
            assert "strict-transport-security" not in r_prod_http.headers

            # Production behind trusted proxy with X-Forwarded-Proto: https -> HSTS enabled
            monkeypatch.setattr(settings, "trusted_proxy_ips", ["127.0.0.1"])
            r_prod_proxy_https = await http_client.get(
                "/api/health", headers={"X-Forwarded-Proto": "https"}
            )
            assert (
                r_prod_proxy_https.headers["strict-transport-security"]
                == "max-age=31536000; includeSubDomains"
            )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as https_client:
            monkeypatch.setattr(settings, "environment", "production")
            r_prod_https = await https_client.get("/api/health")
            assert (
                r_prod_https.headers["strict-transport-security"]
                == "max-age=31536000; includeSubDomains"
            )
