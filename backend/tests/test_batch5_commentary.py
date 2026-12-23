"""Batch 5C asynchronous AI ball-by-ball commentary tests."""

from __future__ import annotations

import asyncio
import os
import secrets
import time
import uuid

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
from app.models import Ball
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service
from app.services.commentary_service import (
    AICommentaryService,
    CommentaryWorker,
    SyncCommentaryEnqueuer,
    load_grounded_delivery_context,
)
from app.services.errors import ServiceUnavailableError
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.realtime import RealtimeHub
from app.services.redis_client import RedisConnectionManager
from app.services.scoring_service import (
    DeliveryInput,
    PenaltyInput,
    build_scoring_service,
)
from app.services.squad_service import build_squad_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_batch5_comm_test"
TEST_SECRET = secrets.token_urlsafe(48)


@pytest.fixture(scope="session")
def b5k_engine():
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
    engine = create_engine(url, pool_size=10, max_overflow=10)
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
def b5k_factory(b5k_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    return sessionmaker(bind=b5k_engine, expire_on_commit=False)


def _seed_match(factory):
    db = factory()
    try:
        tag = uuid.uuid4().hex[:10]
        ts = build_team_service(db)
        ta = ts.create_team(name=f"Cyclones {tag}", short_name=f"CC{tag[:6]}")
        tb = ts.create_team(name=f"Dynamos {tag}", short_name=f"DD{tag[:6]}")
        ps = build_player_service(db)
        pa = [
            ps.create_player(team_id=ta.id, name=f"Aarav {tag}"),
            ps.create_player(team_id=ta.id, name=f"Rohan {tag}"),
        ]
        pb = [ps.create_player(team_id=tb.id, name=f"Imran {tag}")]
        m = build_match_service(db).create_match(
            external_code=f"b5k-{tag}", match_format="T20", team_a_id=ta.id, team_b_id=tb.id
        )
        sq = build_squad_service(db)
        for p in pa + pb:
            sq.add_squad_member(match_id=m.id, player_id=p.id)
        inn = build_innings_service(db).create_innings(
            match_id=m.id, batting_team_id=ta.id, bowling_team_id=tb.id
        ).innings
        return {"match": m, "code": m.external_code, "ta": ta, "tb": tb, "pa": pa, "pb": pb, "inn": inn}
    finally:
        db.close()


def _admin_headers(factory):
    db = factory()
    try:
        res = build_auth_service(db).signup(f"adm-{uuid.uuid4().hex[:8]}@example.com", "password123", "Adm")
        u = UserRepository(db).get_by_id(res.id)
        u.role = "admin"
        db.commit()
        return {"Authorization": f"Bearer {create_access_token(u.id)}"}
    finally:
        db.close()


# ================================================================ Tests
def test_commentary_non_blocking_grounded_and_published(b5k_factory):
    fx = _seed_match(b5k_factory)
    admin_headers = _admin_headers(b5k_factory)
    queue_key = f"krikbuzz:test:comm:{uuid.uuid4().hex[:8]}"
    dedup_prefix = f"krikbuzz:test:dedup:{uuid.uuid4().hex[:8]}"

    seen_prompts = []

    class _SlowAIProvider:
        async def generate_text(self, *, prompt, **kwargs):
            seen_prompts.append(prompt)
            await asyncio.sleep(1.2)
            return "Cracking shot off the front foot!"

    enqueuer = SyncCommentaryEnqueuer(
        get_settings().redis_url,
        queue_key=queue_key,
        dedup_prefix=dedup_prefix,
        max_queue_size=16,
    )
    app = create_app()
    app.state.db_session_factory = b5k_factory
    app.state.realtime = RealtimeHub(app.state.redis_manager)
    app.state.commentary_enqueuer = enqueuer.enqueue
    app.state.commentary_worker = CommentaryWorker(
        session_factory=b5k_factory,
        redis_client_provider=lambda: app.state.redis_manager.client,
        publisher=app.state.realtime.publish_ball,
        commentary_service=AICommentaryService(provider=_SlowAIProvider()),
        queue_key=queue_key,
    )

    def _override_db():
        db = b5k_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db

    try:
        with TestClient(app) as client:
            # Warm up Redis connection pools before measuring request latency
            from app.services.realtime import sync_ball_publisher

            sync_ball_publisher._get_client().ping()
            enqueuer._get_client().ping()
            with client.websocket_connect(f"/ws?matchId={fx['code']}") as ws:
                # 1. Ball API must return immediately without waiting 1.2s for AI
                t0 = time.monotonic()
                sim = client.post(f"/api/matches/{fx['code']}/simulate", headers=admin_headers)
                elapsed = time.monotonic() - t0
                assert sim.status_code == 201
                seq = sim.json()["sequence"]
                assert elapsed < 1.15

                # 2. Ball WS frame arrives before slow AI commentary
                f1 = ws.receive_json()
                assert f1["type"] == "ball" and f1["seq"] == seq

                # 3. Async AI commentary arrives afterwards with matching sequence_no
                f2 = ws.receive_json()
                assert f2["type"] == "ai_commentary"
                assert f2["match_id"] == fx["code"]
                assert f2["sequence_no"] == seq
                assert f2["text"] == "Cracking shot off the front foot!"

                # Verify grounded delivery context contained real player & team names
                assert len(seen_prompts) == 1
                assert fx["ta"].name in seen_prompts[0]
                assert fx["pb"][0].name in seen_prompts[0]
    finally:
        enqueuer.close()


def test_commentary_penalty_skipped_dedup_and_bounded_queue(b5k_factory):
    fx = _seed_match(b5k_factory)
    queue_key = f"krikbuzz:test:comm:{uuid.uuid4().hex[:8]}"
    dedup_prefix = f"krikbuzz:test:dedup:{uuid.uuid4().hex[:8]}"
    enqueuer = SyncCommentaryEnqueuer(
        get_settings().redis_url,
        queue_key=queue_key,
        dedup_prefix=dedup_prefix,
        max_queue_size=2,
    )
    try:
        db = b5k_factory()
        try:
            svc = build_scoring_service(db, commentary_enqueuer=enqueuer.enqueue)
            # Standalone penalty must NOT enqueue delivery commentary
            pen = svc.submit_penalty(
                fx["match"].id,
                PenaltyInput(innings_id=fx["inn"].id, scoring_team_id=fx["ta"].id, penalty_runs=5),
            )
            assert load_grounded_delivery_context(db, fx["match"].id, pen.ball.sequence_no) is None

            # Delivery 1 enqueues; duplicate call for same seq is deduplicated
            d1 = svc.submit_delivery(
                fx["match"].id,
                DeliveryInput(
                    innings_id=fx["inn"].id,
                    batter_id=fx["pa"][0].id,
                    non_striker_id=fx["pa"][1].id,
                    bowler_id=fx["pb"][0].id,
                    runs_batter=4,
                ),
            )
            assert enqueuer.enqueue(fx["match"].id, fx["code"], d1.ball.sequence_no) is False

            # Delivery 2 fills queue (size 2); Delivery 3 drops safely on overflow without failing commit
            d2 = svc.submit_delivery(
                fx["match"].id,
                DeliveryInput(
                    innings_id=fx["inn"].id,
                    batter_id=fx["pa"][0].id,
                    non_striker_id=fx["pa"][1].id,
                    bowler_id=fx["pb"][0].id,
                    runs_batter=1,
                ),
            )
            d3 = svc.submit_delivery(
                fx["match"].id,
                DeliveryInput(
                    innings_id=fx["inn"].id,
                    batter_id=fx["pa"][0].id,
                    non_striker_id=fx["pa"][1].id,
                    bowler_id=fx["pb"][0].id,
                    runs_batter=6,
                ),
            )
            assert d3.ball.sequence_no == d2.ball.sequence_no + 1
        finally:
            db.close()

        # Verify queue length never exceeded max_queue_size=2
        assert enqueuer._get_client().llen(queue_key) == 2
        enqueuer._get_client().delete(queue_key)
    finally:
        enqueuer.close()


async def test_commentary_worker_retries_timeout_and_graceful_shutdown(b5k_factory):
    fx = _seed_match(b5k_factory)
    db = b5k_factory()
    try:
        res = build_scoring_service(db, commentary_enqueuer=lambda *_: True).submit_delivery(
            fx["match"].id,
            DeliveryInput(
                innings_id=fx["inn"].id,
                batter_id=fx["pa"][0].id,
                non_striker_id=fx["pa"][1].id,
                bowler_id=fx["pb"][0].id,
                runs_batter=6,
            ),
        )
    finally:
        db.close()

    attempts = {"count": 0}
    published = []

    class _FlakyProvider:
        async def generate_text(self, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise ServiceUnavailableError("AI provider timed out")
            return "Huge six over long-on!"

    async def _pub(code, payload):
        published.append((code, payload))
        return True

    mgr = RedisConnectionManager(get_settings().redis_url)
    await mgr.connect()
    cfg = Settings(ai_max_retries=2, commentary_worker_concurrency=2)
    worker = CommentaryWorker(
        session_factory=b5k_factory,
        redis_client_provider=lambda: mgr.client,
        publisher=_pub,
        commentary_service=AICommentaryService(provider=_FlakyProvider(), settings=cfg),
        settings=cfg,
        queue_key=f"krikbuzz:test:comm:{uuid.uuid4().hex[:8]}",
        retry_base_delay=0.02,
    )
    try:
        await worker.start()
        assert worker.running is True
        # Idempotent start does not spawn extra tasks
        first_tasks = list(worker._tasks)
        await worker.start()
        assert worker._tasks == first_tasks

        ok = await worker.process_job(
            {"match_id": fx["match"].id, "external_code": fx["code"], "sequence_no": res.ball.sequence_no}
        )
        assert ok is True and attempts["count"] == 2
        assert len(published) == 1
        assert published[0][1]["type"] == "ai_commentary"
        assert published[0][1]["sequence_no"] == res.ball.sequence_no
    finally:
        await worker.stop()
        await mgr.close()
    assert worker.running is False


def test_commentary_redis_failure_does_not_fail_scoring(b5k_factory):
    fx = _seed_match(b5k_factory)
    bad_enqueuer = SyncCommentaryEnqueuer("redis://127.0.0.1:1/0")
    try:
        db = b5k_factory()
        try:
            res = build_scoring_service(
                db,
                publisher=lambda *_: False,
                commentary_enqueuer=bad_enqueuer.enqueue,
            ).submit_delivery(
                fx["match"].id,
                DeliveryInput(
                    innings_id=fx["inn"].id,
                    batter_id=fx["pa"][0].id,
                    non_striker_id=fx["pa"][1].id,
                    bowler_id=fx["pb"][0].id,
                    runs_batter=4,
                ),
            )
            assert db.scalar(select(Ball).where(Ball.id == res.ball.id)) is not None
        finally:
            db.close()
    finally:
        bad_enqueuer.close()
