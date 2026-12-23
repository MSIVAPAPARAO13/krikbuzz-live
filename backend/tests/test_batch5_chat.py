"""Batch 5A real-time fan chat, Redis rate limiting, and WS compatibility tests.

Runs against disposable ``krikbuzz_batch5_chat_test`` PostgreSQL database and
unique per-test Redis keys/channels. Never touches the development database.
"""

from __future__ import annotations

import asyncio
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

from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.models import ChatMessage
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.prediction_service import build_prediction_service
from app.services.realtime import RealtimeHub
from app.services.redis_client import RedisConnectionManager
from app.services.scoring_service import DeliveryInput, build_scoring_service
from app.services.squad_service import build_squad_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_batch5_chat_test"
TEST_SECRET = secrets.token_urlsafe(48)


class _AllowAllAIProvider:
    async def generate_json(self, **kwargs):
        return {"decision": "allowed", "reason": "ok"}

    async def generate_text(self, **kwargs):
        return "Great shot!"


def _url_for(database: str):
    return make_url(get_settings().effective_database_url()).set(database=database)


@pytest.fixture(scope="session")
def b5c_engine():
    admin = create_engine(_url_for("postgres"), isolation_level="AUTOCOMMIT")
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

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = _url_for(TEST_DB_NAME).render_as_string(hide_password=False)
    engine = create_engine(_url_for(TEST_DB_NAME).render_as_string(hide_password=False), pool_size=10, max_overflow=10)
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
def b5c_factory(b5c_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    return sessionmaker(bind=b5c_engine, expire_on_commit=False)


def _configure_app(factory, *, redis_url: str | None = None, ai_provider=None):
    test_app = create_app()
    if redis_url is not None:
        test_app.state.redis_manager = RedisConnectionManager(redis_url)
    test_app.state.realtime = RealtimeHub(test_app.state.redis_manager)
    test_app.state.db_session_factory = factory
    test_app.state.ai_provider = ai_provider or _AllowAllAIProvider()
    # Disable commentary worker in chat tests so no external Redis list interference occurs
    test_app.state.commentary_worker = None

    def _override_get_db():
        db = factory()
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = _override_get_db
    return test_app


def _seed_match(factory):
    db = factory()
    try:
        tag = uuid.uuid4().hex[:10]
        ts = build_team_service(db)
        ta = ts.create_team(name=f"TA {tag}", short_name=f"AA{tag[:6]}")
        tb = ts.create_team(name=f"TB {tag}", short_name=f"BB{tag[:6]}")
        ps = build_player_service(db)
        pa = [ps.create_player(team_id=ta.id, name=f"PA{i}-{tag}") for i in range(2)]
        pb = [ps.create_player(team_id=tb.id, name=f"PB{i}-{tag}") for i in range(1)]
        m = build_match_service(db).create_match(
            external_code=f"b5c-{tag}", match_format="T20", team_a_id=ta.id, team_b_id=tb.id
        )
        sq = build_squad_service(db)
        for p in pa + pb:
            sq.add_squad_member(match_id=m.id, player_id=p.id)
        inn = build_innings_service(db).create_innings(
            match_id=m.id, batting_team_id=ta.id, bowling_team_id=tb.id
        ).innings
        return {"match": m, "code": m.external_code, "pa": pa, "pb": pb, "inn": inn}
    finally:
        db.close()


def _create_user(factory, *, role: str = "fan", name: str = "Ravi"):
    db = factory()
    try:
        res = build_auth_service(db).signup(
            f"{role}-{uuid.uuid4().hex[:10]}@example.com", "password123", name
        )
        user = UserRepository(db).get_by_id(res.id)
        if role != "fan":
            user.role = role
            db.commit()
        return user, {"Authorization": f"Bearer {create_access_token(user.id)}"}
    finally:
        db.close()


# ================================================================ Tests
def test_chat_auth_validation_persistence_and_history_pagination(b5c_factory):
    fx = _seed_match(b5c_factory)
    fan, fan_headers = _create_user(b5c_factory, role="fan", name="Ravi")
    _, admin_headers = _create_user(b5c_factory, role="admin", name="Admin")
    app = _configure_app(b5c_factory)

    with TestClient(app) as client:
        url = f"/api/matches/{fx['code']}/chat"

        # Unauthenticated & admin rejected
        assert client.post(url, json={"text": "Nice shot"}).status_code == 401
        assert client.post(url, json={"text": "Nice shot"}, headers=admin_headers).status_code == 403

        # Invalid payloads & missing match
        assert client.post(url, json={"text": "   "}, headers=fan_headers).status_code == 422
        assert client.post(url, json={"text": "x" * 501}, headers=fan_headers).status_code == 422
        assert client.post(url, json={"text": "ok", "extra": 1}, headers=fan_headers).status_code == 422
        assert client.post("/api/matches/missing/chat", json={"text": "hello"}, headers=fan_headers).status_code == 404

        # Send 3 valid messages
        for idx in range(3):
            resp = client.post(url, json={"text": f"Msg {idx}"}, headers=fan_headers)
            assert resp.status_code == 201
            body = resp.json()
            assert body["user"] == "Ravi"
            assert body["match_id"] == fx["code"]
            assert body["text"] == f"Msg {idx}"
            assert "email" not in body and "password_hash" not in body

        # Insert a rejected row directly to verify GET /chat excludes rejected rows
        db = b5c_factory()
        try:
            db.add(
                ChatMessage(
                    user_id=fan.id,
                    match_id=fx["match"].id,
                    content="Hidden rejected",
                    moderation_status="rejected",
                    moderation_reason="abuse",
                )
            )
            db.commit()
        finally:
            db.close()

        # Public paginated history returns only 3 approved messages newest-first
        p1 = client.get(f"{url}?limit=2&offset=0")
        assert p1.status_code == 200
        d1 = p1.json()
        assert [m["text"] for m in d1["messages"]] == ["Msg 2", "Msg 1"]
        assert d1["meta"] == {"page": 1, "page_size": 2, "total": 3}

        p2 = client.get(f"{url}?limit=2&offset=2")
        assert p2.status_code == 200
        assert [m["text"] for m in p2.json()["messages"]] == ["Msg 0"]


def test_chat_redis_rate_limit_and_concurrent_enforcement(b5c_factory):
    fx = _seed_match(b5c_factory)
    _, fan1_headers = _create_user(b5c_factory, role="fan", name="Fan1")
    _, fan2_headers = _create_user(b5c_factory, role="fan", name="Fan2")
    app = _configure_app(b5c_factory)

    with TestClient(app) as client:
        url = f"/api/matches/{fx['code']}/chat"
        # 5 allowed in 10s, 6th returns 429 with Retry-After
        for i in range(5):
            assert client.post(url, json={"text": f"Shot {i}"}, headers=fan1_headers).status_code == 201
        limited = client.post(url, json={"text": "Shot 6"}, headers=fan1_headers)
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) >= 1

        # Concurrent burst by fan2: 8 requests -> exactly 5 succeed (201), 3 get 429
        async def _burst():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
                tasks = [
                    ac.post(url, json={"text": f"Burst {i}"}, headers=fan2_headers)
                    for i in range(8)
                ]
                return await asyncio.gather(*tasks)

        results = client.portal.call(_burst)
        statuses = [r.status_code for r in results]
        assert statuses.count(201) == 5
        assert statuses.count(429) == 3


def test_chat_redis_failure_on_rate_limit_and_publish_failure_safety(b5c_factory):
    fx = _seed_match(b5c_factory)
    _, fan_headers = _create_user(b5c_factory, role="fan", name="Fan")

    # 1. Redis down during rate limiting -> HTTP 503 (never silently bypasses)
    bad_app = _configure_app(b5c_factory, redis_url="redis://127.0.0.1:1/0")
    client_bad = TestClient(bad_app)
    resp = client_bad.post(
        f"/api/matches/{fx['code']}/chat", json={"text": "Hello"}, headers=fan_headers
    )
    assert resp.status_code == 503

    # 2. Redis publish fails AFTER DB commit -> message remains saved and returns 201
    app = _configure_app(b5c_factory)
    with TestClient(app) as client:
        async def _failing_pub(*args, **kwargs):
            raise RuntimeError("publish failed")

        app.state.realtime.publish_ball = _failing_pub
        ok = client.post(
            f"/api/matches/{fx['code']}/chat", json={"text": "Saved despite pub error"}, headers=fan_headers
        )
        assert ok.status_code == 201

    db = b5c_factory()
    try:
        rows = db.scalars(select(ChatMessage).where(ChatMessage.match_id == fx["match"].id)).all()
        assert len(rows) == 1 and rows[0].content == "Saved despite pub error"
    finally:
        db.close()


def test_ws_mixed_ball_chat_commentary_and_prediction_events(b5c_factory):
    fx = _seed_match(b5c_factory)
    fx_other = _seed_match(b5c_factory)
    fan, fan_headers = _create_user(b5c_factory, role="fan", name="MixFan")
    app = _configure_app(b5c_factory)

    with TestClient(app) as client:
        # Fan predicts over 1
        assert client.post(
            f"/api/matches/{fx['code']}/predictions",
            json={"innings": 1, "over": 1, "bucket": "0-5"},
            headers=fan_headers,
        ).status_code == 201

        with (
            client.websocket_connect(f"/ws?matchId={fx['code']}&since=0") as ws,
            client.websocket_connect(f"/ws?matchId={fx_other['code']}&since=0") as ws_other,
        ):
            # 1. Chat message event
            chat_resp = client.post(
                f"/api/matches/{fx['code']}/chat",
                json={"text": "Go team!"},
                headers=fan_headers,
            )
            assert chat_resp.status_code == 201
            chat_frame = ws.receive_json()
            assert chat_frame["type"] == "chat_message"
            assert chat_frame["match_id"] == fx["code"]
            assert chat_frame["message"]["display_name"] == "MixFan"
            assert chat_frame["message"]["text"] == "Go team!"

            # 2. Complete over 1 (6 balls) + synthetic ai_commentary event
            db = b5c_factory()
            try:
                svc = build_scoring_service(db)
                for _ in range(6):
                    svc.submit_delivery(
                        fx["match"].id,
                        DeliveryInput(
                            innings_id=fx["inn"].id,
                            batter_id=fx["pa"][0].id,
                            non_striker_id=fx["pa"][1].id,
                            bowler_id=fx["pb"][0].id,
                            runs_batter=0,
                        ),
                    )
            finally:
                db.close()

            client.portal.call(
                app.state.realtime.publish_ball,
                fx["code"],
                {
                    "type": "ai_commentary",
                    "match_id": fx["code"],
                    "sequence_no": 6,
                    "text": "Maiden over!",
                    "created_at": "2026-12-23T00:00:00+00:00",
                },
            )

            ball_seqs = []
            seen_types = set()
            for _ in range(9):
                frame = ws.receive_json()
                seen_types.add(frame["type"])
                if frame["type"] == "ball":
                    ball_seqs.append(frame["seq"])

            assert ball_seqs == [1, 2, 3, 4, 5, 6]
            assert {"ball", "prediction_settled", "leaderboard_update", "ai_commentary"} <= seen_types

            # Other match must NOT have received any of fx's events
            ws_other.send_text("ping")
            assert ws_other.receive_json() == {"type": "pong"}
