"""Batch 5B AI chat moderation tests (fail-closed, mocked providers, log safety)."""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import uuid

import httpx
import pytest
import redis.asyncio as aioredis
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.models import ChatMessage
from app.repositories import UserRepository
from app.services.ai_provider import GeminiAIProvider
from app.services.auth_service import build_auth_service
from app.services.chat_moderation_service import ChatModerationService
from app.services.errors import ServiceUnavailableError
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.realtime import RealtimeHub
from app.services.redis_client import RedisConnectionManager
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_batch5_mod_test"
TEST_SECRET = secrets.token_urlsafe(48)


@pytest.fixture(scope="session")
def b5m_engine():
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
def b5m_factory(b5m_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    return sessionmaker(bind=b5m_engine, expire_on_commit=False)


def _setup_app(factory, provider):
    app = create_app()
    app.state.realtime = RealtimeHub(app.state.redis_manager)
    app.state.db_session_factory = factory
    app.state.ai_provider = provider
    app.state.commentary_worker = None

    def _override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    return app


def _seed_match_and_fan(factory):
    db = factory()
    try:
        tag = uuid.uuid4().hex[:10]
        ts = build_team_service(db)
        ta = ts.create_team(name=f"TA {tag}", short_name=f"AA{tag[:6]}")
        tb = ts.create_team(name=f"TB {tag}", short_name=f"BB{tag[:6]}")
        m = build_match_service(db).create_match(
            external_code=f"b5m-{tag}", match_format="T20", team_a_id=ta.id, team_b_id=tb.id
        )
        build_innings_service(db).create_innings(match_id=m.id, batting_team_id=ta.id, bowling_team_id=tb.id)
        res = build_auth_service(db).signup(f"mod-{tag}@example.com", "password123", "ModFan")
        return m, {"Authorization": f"Bearer {create_access_token(res.id)}"}
    finally:
        db.close()


# ================================================================ Tests
def test_moderation_allows_safe_and_blocks_abusive_without_persisting_or_broadcasting(b5m_factory):
    match, headers = _seed_match_and_fan(b5m_factory)

    class _KeywordModProvider:
        async def generate_json(self, *, prompt, **kwargs):
            if "idiot" in prompt.lower() or "hate" in prompt.lower():
                return {"decision": "blocked", "reason": "harassment"}
            return {"decision": "allowed", "reason": "safe"}

    app = _setup_app(b5m_factory, _KeywordModProvider())
    with TestClient(app) as client:
        with client.websocket_connect(f"/ws?matchId={match.external_code}") as ws:
            # Blocked message -> 422, not saved, not broadcast
            blocked = client.post(
                f"/api/matches/{match.external_code}/chat",
                json={"text": "You are an idiot"},
                headers=headers,
            )
            assert blocked.status_code == 422

            # Allowed message -> 201, saved, and broadcast
            allowed = client.post(
                f"/api/matches/{match.external_code}/chat",
                json={"text": "What a cover drive!"},
                headers=headers,
            )
            assert allowed.status_code == 201
            frame = ws.receive_json()
            assert frame["type"] == "chat_message"
            assert frame["message"]["text"] == "What a cover drive!"

    db = b5m_factory()
    try:
        rows = db.scalars(select(ChatMessage).where(ChatMessage.match_id == match.id)).all()
        assert [r.content for r in rows] == ["What a cover drive!"]
    finally:
        db.close()


@pytest.mark.parametrize(
    "bad_provider_mode",
    ["timeout", "invalid_json", "unknown_decision", "missing_key", "unconfigured"],
)
def test_moderation_fail_closed_behavior_and_log_safety(b5m_factory, bad_provider_mode, caplog):
    match, headers = _seed_match_and_fan(b5m_factory)
    secret_sentinel = "SENSITIVE_SECRET_TEXT_XYZ"

    class _FaultyProvider:
        async def generate_json(self, **kwargs):
            if bad_provider_mode == "timeout":
                raise ServiceUnavailableError("AI provider timed out")
            if bad_provider_mode == "invalid_json":
                raise ServiceUnavailableError("AI provider returned invalid JSON")
            if bad_provider_mode == "unknown_decision":
                return {"decision": "maybe"}
            if bad_provider_mode == "missing_key":
                return {"reason": "oops"}
            raise ServiceUnavailableError("AI provider is not configured")

    app = _setup_app(b5m_factory, _FaultyProvider())
    caplog.set_level(logging.WARNING)
    with TestClient(app) as client:
        resp = client.post(
            f"/api/matches/{match.external_code}/chat",
            json={"text": f"Check {secret_sentinel}"},
            headers=headers,
        )
        assert resp.status_code == 503
        # Error response must not leak raw provider exception internals
        assert "traceback" not in resp.text.lower()
        assert secret_sentinel not in resp.text

    # Nothing persisted
    db = b5m_factory()
    try:
        assert db.scalars(select(ChatMessage).where(ChatMessage.match_id == match.id)).all() == []
    finally:
        db.close()

    # Sensitive message text never logged
    assert secret_sentinel not in caplog.text


async def test_gemini_provider_header_auth_and_fail_closed_parsing(caplog):
    fake_key = "test-secret-gemini-key-12345"
    cfg = Settings(
        gemini_api_key=SecretStr(fake_key),
        ai_provider="gemini",
        ai_timeout_seconds=1.0,
    )

    captured_headers = {}
    captured_url = ""

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_url
        captured_url = str(request.url)
        captured_headers.update(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": '{"decision": "allowed", "reason": "ok"}'}]}}
                ]
            },
        )

    provider = GeminiAIProvider(cfg, transport=httpx.MockTransport(_handler))
    mod = ChatModerationService(provider=provider, settings=cfg)
    decision = await mod.moderate("Great bowling!")
    await provider.close()

    assert decision.status == "allowed"
    assert captured_headers.get("x-goog-api-key") == fake_key
    assert fake_key not in captured_url
    assert fake_key not in caplog.text

    # Unconfigured key fails closed
    unconfigured = Settings(gemini_api_key=None, ai_api_key=None)
    p_unconf = GeminiAIProvider(unconfigured)
    with pytest.raises(ServiceUnavailableError):
        await ChatModerationService(provider=p_unconf, settings=unconfigured).moderate("hi")
