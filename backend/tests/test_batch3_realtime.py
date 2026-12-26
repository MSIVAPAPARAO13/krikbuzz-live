"""Batch 3 real-time WebSocket, Redis Pub/Sub, replay, and recovery tests.

Runs against disposable ``krikbuzz_batch3_test`` PostgreSQL database and
unique per-test Redis Pub/Sub channels. Never touches the development database.
"""

from __future__ import annotations

import asyncio
import json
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
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.api.deps import get_auth_service, get_user_repository
from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.realtime import RealtimeHub, SyncRedisBallPublisher, ball_channel
from app.services.redis_client import RedisConnectionManager
from app.services.scoring_service import (
    DeliveryInput,
    PenaltyInput,
    build_scoring_service,
)
from app.services.squad_service import build_squad_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_batch3_test"
TEST_SECRET = secrets.token_urlsafe(48)


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def b3_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"PostgreSQL unavailable; batch3 tests skipped. ({exc.orig})")
        raise

    # Verify Redis availability up front.
    async def _ping_redis():
        client = aioredis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            await client.ping()
        finally:
            await client.aclose()

    try:
        asyncio.run(_ping_redis())
    except Exception as exc:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
        admin.dispose()
        pytest.skip(f"Redis unavailable; batch3 tests skipped. ({exc})")

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = _url_string(_url_for(TEST_DB_NAME))
    engine = create_engine(_url_string(_url_for(TEST_DB_NAME)))
    assert engine.url.database == TEST_DB_NAME
    assert engine.url.database != make_url(get_settings().effective_database_url()).database
    try:
        command.upgrade(Config("alembic.ini"), "head")
        yield engine
    finally:
        engine.dispose()
        os.environ.pop("KRIKBUZZ_MIGRATION_DATABASE_URL", None)
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture()
def b3_factory(b3_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    return sessionmaker(bind=b3_engine, expire_on_commit=False)


def _configure_app(factory, *, max_queue_size: int = 256, redis_url: str | None = None):
    test_app = create_app()
    test_app.state.commentary_worker = None
    test_app.state.commentary_enqueuer = lambda *_: False
    if redis_url is not None:
        test_app.state.redis_manager = RedisConnectionManager(redis_url)
    test_app.state.realtime = RealtimeHub(
        test_app.state.redis_manager,
        max_queue_size=max_queue_size,
        reconnect_base_delay=0.05,
        reconnect_max_delay=0.2,
    )
    test_app.state.db_session_factory = factory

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


def _seed_match_fixture(factory):
    db = factory()
    try:
        tag = uuid.uuid4().hex[:10]
        team_svc = build_team_service(db)
        team_a = team_svc.create_team(name=f"TA {tag}", short_name=f"AA{tag[:6]}")
        team_b = team_svc.create_team(name=f"TB {tag}", short_name=f"BB{tag[:6]}")

        player_svc = build_player_service(db)
        pa = [player_svc.create_player(team_id=team_a.id, name=f"PA{i}-{tag}") for i in range(3)]
        pb = [player_svc.create_player(team_id=team_b.id, name=f"PB{i}-{tag}") for i in range(2)]

        match_svc = build_match_service(db)
        match = match_svc.create_match(
            external_code=f"b3-{tag}",
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
        )

        squad_svc = build_squad_service(db)
        for p in pa + pb:
            squad_svc.add_squad_member(match_id=match.id, player_id=p.id)

        inn_svc = build_innings_service(db)
        inn1 = inn_svc.create_innings(
            match_id=match.id, batting_team_id=team_a.id, bowling_team_id=team_b.id
        ).innings
        inn2 = inn_svc.create_innings(
            match_id=match.id, batting_team_id=team_b.id, bowling_team_id=team_a.id
        ).innings
        return {
            "match": match,
            "code": match.external_code,
            "team_a": team_a,
            "team_b": team_b,
            "pa": pa,
            "pb": pb,
            "inn1": inn1,
            "inn2": inn2,
        }
    finally:
        db.close()


def _admin_headers(factory) -> dict[str, str]:
    db = factory()
    try:
        result = build_auth_service(db).signup(
            f"adm-{uuid.uuid4().hex[:10]}@example.com", "password123", "Admin"
        )
        user = UserRepository(db).get_by_id(result.id)
        user.role = "admin"
        db.commit()
        return {"Authorization": f"Bearer {create_access_token(user.id)}"}
    finally:
        db.close()


def _submit_delivery(factory, fx, *, innings_id=None, runs=1, wicket=False):
    db = factory()
    try:
        svc = build_scoring_service(db, commentary_enqueuer=lambda *_: False)
        inn_id = innings_id if innings_id is not None else fx["inn1"].id
        batter = fx["pa"][0].id if inn_id == fx["inn1"].id else fx["pb"][0].id
        non_striker = fx["pa"][1].id if inn_id == fx["inn1"].id else fx["pb"][1].id
        bowler = fx["pb"][0].id if inn_id == fx["inn1"].id else fx["pa"][0].id
        return svc.submit_delivery(
            fx["match"].id,
            DeliveryInput(
                innings_id=inn_id,
                batter_id=batter,
                non_striker_id=non_striker,
                bowler_id=bowler,
                runs_batter=runs,
                wicket_type="bowled" if wicket else None,
                player_out_id=batter if wicket else None,
            ),
        )
    finally:
        db.close()


def _submit_penalty(factory, fx, *, innings_id=None, team_id=None, runs=5):
    db = factory()
    try:
        svc = build_scoring_service(db)
        return svc.submit_penalty(
            fx["match"].id,
            PenaltyInput(
                innings_id=innings_id if innings_id is not None else fx["inn1"].id,
                scoring_team_id=team_id if team_id is not None else fx["team_a"].id,
                penalty_runs=runs,
            ),
        )
    finally:
        db.close()


# ================================================================ A. WebSocket connection
def test_ws_connection_validation_and_soft_delete(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    app = _configure_app(b3_factory)

    with TestClient(app) as client:
        # Valid match with default since=0 connects cleanly
        with client.websocket_connect(f"/ws?matchId={fx['code']}") as ws:
            ws.send_text("ping")
            assert ws.receive_json() == {"type": "pong"}

        # Nonexistent match rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws?matchId=nonexistent-match"):
                pass

        # Malformed/negative since rejected
        for bad_since in ("-1", "abc", "1.5"):
            with pytest.raises(WebSocketDisconnect):
                with client.websocket_connect(f"/ws?matchId={fx['code']}&since={bad_since}"):
                    pass

        # Missing matchId rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws"):
                pass

        # Soft-deleted match rejected
        db = b3_factory()
        try:
            m = build_match_service(db).get_match(fx["match"].id)
            m.deleted_at = text("now()")
            db.commit()
        finally:
            db.close()

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws?matchId={fx['code']}"):
                pass


# ================================================================ B. Historical replay
def test_ws_historical_replay_since_delivery_and_penalty(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    r1 = _submit_delivery(b3_factory, fx, runs=4)
    r2 = _submit_delivery(b3_factory, fx, runs=1)
    # Put 6 legal balls in innings 2 so next delivery & penalty are innings=2, over=2
    for _ in range(6):
        _submit_delivery(b3_factory, fx, innings_id=fx["inn2"].id, runs=1)
    r9 = _submit_delivery(b3_factory, fx, innings_id=fx["inn2"].id, runs=6)
    r10 = _submit_penalty(b3_factory, fx, innings_id=fx["inn2"].id, team_id=fx["team_b"].id, runs=5)

    app = _configure_app(b3_factory)
    with TestClient(app) as client:
        # since=r2.ball.sequence_no replays only 3..10 in ascending order
        with client.websocket_connect(
            f"/ws?matchId={fx['code']}&since={r2.ball.sequence_no}"
        ) as ws:
            msgs = [ws.receive_json() for _ in range(8)]

        seqs = [m["seq"] for m in msgs]
        assert seqs == list(range(r2.ball.sequence_no + 1, r10.ball.sequence_no + 1))

        # Check delivery event in innings 2 over 2
        d_msg = msgs[-2]
        assert d_msg["type"] == "ball"
        assert d_msg["seq"] == r9.ball.sequence_no
        assert d_msg["match_id"] == fx["code"]
        assert d_msg["innings"] == 2
        assert d_msg["over"] == 2
        assert d_msg["event"] == "delivery"
        assert d_msg["delivery"]["runs_batter"] == 6

        # Check penalty event in innings 2 over 2
        p_msg = msgs[-1]
        assert p_msg["type"] == "ball"
        assert p_msg["seq"] == r10.ball.sequence_no
        assert p_msg["match_id"] == fx["code"]
        assert p_msg["innings"] == 2
        assert p_msg["over"] == 2
        assert p_msg["event"] == "penalty"
        assert p_msg["penalty"]["penalty_runs"] == 5


# ================================================================ C. Live broadcasting & commit safety
def test_ws_live_broadcasting_isolation_and_commit_safety(b3_factory):
    fx1 = _seed_match_fixture(b3_factory)
    fx2 = _seed_match_fixture(b3_factory)
    app = _configure_app(b3_factory)

    with TestClient(app) as client:
        with (
            client.websocket_connect(f"/ws?matchId={fx1['code']}") as ws1_a,
            client.websocket_connect(f"/ws?matchId={fx1['code']}") as ws1_b,
            client.websocket_connect(f"/ws?matchId={fx2['code']}") as ws2,
        ):
            # Failed delivery (rolls back) must NOT publish anything
            db = b3_factory()
            try:
                svc = build_scoring_service(db)
                with pytest.raises(ValueError):
                    svc.submit_delivery(
                        fx1["match"].id,
                        DeliveryInput(
                            innings_id=fx1["inn1"].id,
                            batter_id=999999,
                            non_striker_id=fx1["pa"][1].id,
                            bowler_id=fx1["pb"][0].id,
                        ),
                    )
            finally:
                db.close()

            # Valid committed delivery reaches both clients on fx1
            res = _submit_delivery(b3_factory, fx1, runs=4)
            msg_a = ws1_a.receive_json()
            msg_b = ws1_b.receive_json()
            assert msg_a["seq"] == res.ball.sequence_no and msg_a["delivery"]["runs_batter"] == 4
            assert msg_b == msg_a

            # Client on fx2 receives only fx2 events, not fx1's ball
            res2 = _submit_delivery(b3_factory, fx2, runs=2)
            msg_2 = ws2.receive_json()
            assert msg_2["match_id"] == fx2["code"] and msg_2["seq"] == res2.ball.sequence_no

    # Failed Redis publish must NOT roll back or fail a committed ball
    db = b3_factory()
    try:
        bad_pub = SyncRedisBallPublisher("redis://127.0.0.1:1/0")
        svc = build_scoring_service(db, publisher=bad_pub.publish)
        res_ok = svc.submit_delivery(
            fx1["match"].id,
            DeliveryInput(
                innings_id=fx1["inn1"].id,
                batter_id=fx1["pa"][0].id,
                non_striker_id=fx1["pa"][1].id,
                bowler_id=fx1["pb"][0].id,
                runs_batter=6,
            ),
        )
        assert res_ok.ball.sequence_no == res.ball.sequence_no + 1
        bad_pub.close()
    finally:
        db.close()


# ================================================================ D. Ordering, dedup, and gap recovery
def test_ws_dedup_out_of_order_and_gap_recovery(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    r1 = _submit_delivery(b3_factory, fx, runs=1)
    app = _configure_app(b3_factory)
    pub = SyncRedisBallPublisher(get_settings().redis_url)

    try:
        with TestClient(app) as client:
            with client.websocket_connect(f"/ws?matchId={fx['code']}&since=0") as ws:
                first = ws.receive_json()
                assert first["seq"] == r1.ball.sequence_no

                # Commit balls 2 and 3 silently (no-op publisher) to simulate missed Redis messages
                db = b3_factory()
                try:
                    svc = build_scoring_service(db, publisher=lambda code, payload: True)
                    r2 = svc.submit_delivery(
                        fx["match"].id,
                        DeliveryInput(
                            innings_id=fx["inn1"].id,
                            batter_id=fx["pa"][0].id,
                            non_striker_id=fx["pa"][1].id,
                            bowler_id=fx["pb"][0].id,
                            runs_batter=2,
                        ),
                    )
                    r3 = svc.submit_delivery(
                        fx["match"].id,
                        DeliveryInput(
                            innings_id=fx["inn1"].id,
                            batter_id=fx["pa"][0].id,
                            non_striker_id=fx["pa"][1].id,
                            bowler_id=fx["pb"][0].id,
                            runs_batter=3,
                        ),
                    )
                finally:
                    db.close()

                # Duplicate of seq=1 must be discarded; seq=3 arriving early must recover seq=2 from PG
                pub.publish(fx["code"], first)
                from app.services.scoring_service import ball_to_stream_event, build_ball_ws_payload

                payload3 = build_ball_ws_payload(
                    ball_to_stream_event(r3.ball, 1), fx["code"]
                )
                payload2 = build_ball_ws_payload(
                    ball_to_stream_event(r2.ball, 1), fx["code"]
                )
                pub.publish(fx["code"], payload3)
                # Delayed out-of-order seq=2 + duplicate seq=3
                pub.publish(fx["code"], payload2)
                pub.publish(fx["code"], payload3)

                m2 = ws.receive_json()
                m3 = ws.receive_json()
                assert m2["seq"] == 2 and m2["delivery"]["runs_batter"] == 2
                assert m3["seq"] == 3 and m3["delivery"]["runs_batter"] == 3

                # Confirm delayed duplicates were dropped by checking ping responds next
                ws.send_text("ping")
                assert ws.receive_json() == {"type": "pong"}
    finally:
        pub.close()


# ================================================================ E. Replay race prevention
def test_ws_replay_race_prevention_zero_gap_zero_duplicate(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    r1 = _submit_delivery(b3_factory, fx, runs=1)
    r2 = _submit_delivery(b3_factory, fx, runs=4)

    app = _configure_app(b3_factory)
    hook_fired = {"count": 0}

    def _commit_ball_during_replay():
        # Executed strictly after Step B+C captured H=2 and fetched (1, 2],
        # before Step D drains the live queue.
        hook_fired["count"] += 1
        _submit_delivery(b3_factory, fx, runs=6)

    app.state.ws_after_replay_hook = _commit_ball_during_replay

    with TestClient(app) as client:
        with client.websocket_connect(
            f"/ws?matchId={fx['code']}&since={r1.ball.sequence_no}"
        ) as ws:
            msg2 = ws.receive_json()
            msg3 = ws.receive_json()
            assert msg2["seq"] == r2.ball.sequence_no and msg2["delivery"]["runs_batter"] == 4
            assert msg3["seq"] == 3 and msg3["delivery"]["runs_batter"] == 6

            # Verify no duplicate was buffered
            ws.send_text("ping")
            assert ws.receive_json() == {"type": "pong"}

    assert hook_fired["count"] == 1


# ================================================================ F. Reconnection & Redis recovery
def test_ws_reconnection_and_redis_disconnect_recovery(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    r1 = _submit_delivery(b3_factory, fx, runs=1)
    app = _configure_app(b3_factory)

    with TestClient(app) as client:
        # 1. Client connects, receives seq 1, disconnects
        with client.websocket_connect(f"/ws?matchId={fx['code']}&since=0") as ws:
            assert ws.receive_json()["seq"] == r1.ball.sequence_no

        # 2. Balls 2, 3, 4 committed while client is disconnected
        r2 = _submit_delivery(b3_factory, fx, runs=2)
        r3 = _submit_delivery(b3_factory, fx, runs=3)
        r4 = _submit_delivery(b3_factory, fx, runs=4)

        # 3. Client reconnects with since=1 -> receives 2, 3, 4 in order
        with client.websocket_connect(
            f"/ws?matchId={fx['code']}&since={r1.ball.sequence_no}"
        ) as ws:
            replayed = [ws.receive_json() for _ in range(3)]
            assert [m["seq"] for m in replayed] == [2, 3, 4]

            # 4. Simulate Redis PubSub drop while ball 5 is committed directly to PG
            hub: RealtimeHub = app.state.realtime
            # Commit ball 5 with no-op publisher while subscriber reconnects
            db = b3_factory()
            try:
                svc = build_scoring_service(db, publisher=lambda c, p: True)
                svc.submit_delivery(
                    fx["match"].id,
                    DeliveryInput(
                        innings_id=fx["inn1"].id,
                        batter_id=fx["pa"][0].id,
                        non_striker_id=fx["pa"][1].id,
                        bowler_id=fx["pb"][0].id,
                        runs_batter=6,
                    ),
                )
            finally:
                db.close()

            client.portal.call(hub.force_disconnect_pubsub_for_test)

            # Client receives status updates and recovered ball seq=5
            received_seqs = []
            for _ in range(5):
                frame = ws.receive_json()
                if frame["type"] == "ball":
                    received_seqs.append(frame["seq"])
                    break
                assert frame["type"] == "status"
            assert received_seqs == [5]


def test_ws_redis_unavailable_returns_recoverable_error(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    # Build an app whose Redis is unreachable (bad port), bypassing lifespan check
    bad_app = _configure_app(b3_factory, redis_url="redis://127.0.0.1:1/0")
    client = TestClient(bad_app)
    with client.websocket_connect(f"/ws?matchId={fx['code']}") as ws:
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == "redis_unavailable"
        assert err["recoverable"] is True
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == 1013


# ================================================================ G. Multi-instance behavior
def test_ws_multi_instance_redis_pubsub_fanout(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    admin_headers = _admin_headers(b3_factory)

    app_a = _configure_app(b3_factory)
    app_b = _configure_app(b3_factory)

    with TestClient(app_a) as client_a, TestClient(app_b) as client_b:
        with (
            client_a.websocket_connect(f"/ws?matchId={fx['code']}") as ws_a,
            client_b.websocket_connect(f"/ws?matchId={fx['code']}") as ws_b,
        ):
            # Trigger delivery through Instance A's HTTP endpoint
            resp = client_a.post(
                f"/api/matches/{fx['code']}/simulate", headers=admin_headers
            )
            assert resp.status_code == 201
            expected_seq = resp.json()["sequence"]

            msg_a = ws_a.receive_json()
            msg_b = ws_b.receive_json()
            assert msg_a["seq"] == expected_seq and msg_a["match_id"] == fx["code"]
            assert msg_b == msg_a


# ================================================================ H. Backpressure
def test_ws_slow_client_backpressure_and_fast_client_isolation(b3_factory, monkeypatch):
    from fastapi import WebSocket

    fx = _seed_match_fixture(b3_factory)
    app = _configure_app(b3_factory, max_queue_size=3)

    # Make the first WebSocket client slow to drain sends so its bounded queue fills.
    original_send_json = WebSocket.send_json
    slow_ws_seen = {"id": None}

    async def _slow_first_client_send(self, data, mode="text"):
        if slow_ws_seen["id"] is None:
            slow_ws_seen["id"] = id(self)
        if id(self) == slow_ws_seen["id"] and isinstance(data, dict) and data.get("type") == "ball":
            await asyncio.sleep(0.4)
        return await original_send_json(self, data, mode=mode)

    monkeypatch.setattr(WebSocket, "send_json", _slow_first_client_send)

    with TestClient(app) as client:
        with client.websocket_connect(f"/ws?matchId={fx['code']}") as slow_ws:
            # Trigger a pong on slow_ws first so slow_ws_seen["id"] deterministically binds to slow_ws.
            slow_ws.send_text("ping")
            assert slow_ws.receive_json() == {"type": "pong"}

            with client.websocket_connect(f"/ws?matchId={fx['code']}") as fast_ws:
                hub: RealtimeHub = app.state.realtime
                assert hub.connection_count(fx["code"]) == 2

                # Broadcast 10 events rapidly; slow_ws queue (maxsize=3) overflows & disconnects
                for _ in range(10):
                    _submit_delivery(b3_factory, fx, runs=1)

                # Fast client receives all 10 in order without blocking
                fast_seqs = [fast_ws.receive_json()["seq"] for _ in range(10)]
                assert fast_seqs == list(range(1, 11))

                # Slow client was evicted from hub and receives slow_consumer close
                deadline = time.monotonic() + 3.0
                while hub.connection_count(fx["code"]) > 1 and time.monotonic() < deadline:
                    time.sleep(0.05)
                assert hub.connection_count(fx["code"]) == 1

                saw_disconnect = False
                for _ in range(10):
                    try:
                        frame = slow_ws.receive_json()
                        if frame.get("type") == "error":
                            assert frame["code"] == "slow_consumer"
                    except WebSocketDisconnect:
                        saw_disconnect = True
                        break
                assert saw_disconnect is True


# ================================================================ I. Lifecycle & Heartbeat
async def test_realtime_hub_lifecycle_no_duplicate_subscriber_or_leaks():
    mgr = RedisConnectionManager(get_settings().redis_url)
    try:
        await mgr.connect()
    except Exception as exc:
        pytest.skip(f"Redis unavailable ({exc})")

    hub = RealtimeHub(mgr)
    try:
        await hub.start()
        first_task = hub._subscriber_task
        assert first_task is not None and not first_task.done()
        # Calling start() again must NOT spawn a duplicate subscriber task
        await hub.start()
        assert hub._subscriber_task is first_task
    finally:
        await hub.stop()
        await mgr.close()

    assert hub.subscriber_running is False
    assert hub.connection_count() == 0


def test_ws_heartbeat_and_clean_unregister_on_disconnect(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    app = _configure_app(b3_factory)
    app.state.ws_heartbeat_interval = 0.2

    with TestClient(app) as client:
        hub: RealtimeHub = app.state.realtime
        with client.websocket_connect(f"/ws?matchId={fx['code']}") as ws:
            assert hub.connection_count(fx["code"]) == 1
            ping_msg = ws.receive_json()
            assert ping_msg == {"type": "ping"}
            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

        deadline = time.monotonic() + 2.0
        while hub.connection_count(fx["code"]) > 0 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert hub.connection_count(fx["code"]) == 0


# ================================================================ Regression checks
def test_batch3_existing_http_endpoints_unchanged(b3_factory):
    fx = _seed_match_fixture(b3_factory)
    admin_headers = _admin_headers(b3_factory)
    app = _configure_app(b3_factory)

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}

        signup = client.post(
            "/api/auth/signup",
            json={
                "email": f"fan-{uuid.uuid4().hex[:10]}@example.com",
                "password": "password123",
                "name": "Fan",
            },
        )
        assert signup.status_code == 201 and "token" in signup.json()

        matches = client.get("/api/matches")
        assert matches.status_code == 200

        sim = client.post(f"/api/matches/{fx['code']}/simulate", headers=admin_headers)
        assert sim.status_code == 201

        balls = client.get(f"/api/matches/{fx['code']}/balls?since=0")
        assert balls.status_code == 200 and len(balls.json()["balls"]) == 1

        sb = client.get(f"/api/matches/{fx['code']}/scoreboard")
        assert sb.status_code == 200 and sb.json()["match"] == fx["code"]


# ================================================================ J. 50-Client WS Load, Latency & Simultaneous Reconnect
async def test_ws_50_simultaneous_clients_latency_and_reconnect_replay(b3_factory):
    """Verify 50 concurrent WS clients receive every committed ball < 1s with zero loss/duplicates,
    and handle simultaneous mid-stream reconnects with sequence replay."""
    import socket
    import statistics
    import threading

    import uvicorn
    import websockets
    from fastapi.concurrency import run_in_threadpool

    from app.services.realtime import SyncRedisBallPublisher

    fx = _seed_match_fixture(b3_factory)
    redis_url = get_settings().redis_url.replace("://localhost:", "://127.0.0.1:")
    app = _configure_app(b3_factory, redis_url=redis_url)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.listen(128)

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    server_thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [sock]},
        daemon=True,
    )
    server_thread.start()

    pub = SyncRedisBallPublisher(redis_url)
    pub._get_client().ping()  # pre-warm persistent publisher socket
    try:
        deadline = time.monotonic() + 8.0
        while not (server.started and getattr(app.state, "realtime", None) and app.state.realtime.subscriber_running):
            if time.monotonic() > deadline:
                pytest.fail("Uvicorn/RealtimeHub did not start within 8s")
            await asyncio.sleep(0.05)

        hub: RealtimeHub = app.state.realtime
        num_clients = 50
        num_live_balls = 10
        ws_url = f"ws://127.0.0.1:{port}/ws?matchId={fx['code']}&since=0"

        sockets = await asyncio.gather(
            *[websockets.connect(ws_url) for _ in range(num_clients)]
        )
        try:
            wait_deadline = time.monotonic() + 8.0
            while hub.connection_count(fx["code"]) < num_clients:
                if time.monotonic() > wait_deadline:
                    pytest.fail(
                        f"Expected {num_clients} connected clients, got {hub.connection_count(fx['code'])}"
                    )
                await asyncio.sleep(0.02)

            # Confirm all 50 clients have finished Step B/C replay and entered live _sender_loop
            async def _await_live_ready(ws) -> None:
                await ws.send('{"type":"ping"}')
                while True:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=8.0))
                    if msg.get("type") == "pong":
                        return

            await asyncio.gather(*(_await_live_ready(ws) for ws in sockets))

            received_seqs: list[list[int]] = [[] for _ in range(num_clients)]
            latencies_ms: list[float] = []
            latencies_by_seq: dict[int, list[float]] = {}
            publish_times: dict[int, float] = {}
            t_test_start = time.perf_counter()

            async def _drain_until(client_idx: int, ws, target_seq: int) -> None:
                while not received_seqs[client_idx] or received_seqs[client_idx][-1] < target_seq:
                    raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    msg = json.loads(raw)
                    if msg.get("type") == "ball":
                        seq = int(msg["seq"])
                        t_recv = time.perf_counter()
                        received_seqs[client_idx].append(seq)
                        t_pub = publish_times.get(seq)
                        if t_pub is not None:
                            ms = (t_recv - t_pub) * 1000.0
                            latencies_ms.append(ms)
                            latencies_by_seq.setdefault(seq, []).append(ms)

            def _submit_ball_sync(runs_val: int) -> int:
                db = b3_factory()
                try:
                    def _timed_pub(code: str, payload: dict) -> bool:
                        publish_times[int(payload["seq"])] = time.perf_counter()
                        print(f"[PUB] seq={payload['seq']} at +{(publish_times[int(payload['seq'])]-t_test_start)*1000:.1f}ms", flush=True)
                        return pub.publish(code, payload)

                    res = build_scoring_service(
                        db,
                        publisher=_timed_pub,
                        commentary_enqueuer=lambda *_: False,
                        summary_enqueuer=lambda *_: False,
                    ).submit_delivery(
                        fx["match"].id,
                        DeliveryInput(
                            innings_id=fx["inn1"].id,
                            batter_id=fx["pa"][0].id,
                            non_striker_id=fx["pa"][1].id,
                            bowler_id=fx["pb"][0].id,
                            runs_batter=runs_val,
                        ),
                    )
                    return res.ball.sequence_no
                finally:
                    db.close()

            def _produce_ten_balls_in_worker() -> None:
                for i in range(num_live_balls):
                    _submit_ball_sync(i % 4)
                    time.sleep(0.05)

            readers = [
                asyncio.create_task(_drain_until(idx, ws, num_live_balls))
                for idx, ws in enumerate(sockets)
            ]

            try:
                await asyncio.sleep(0.02)
                await asyncio.to_thread(_produce_ten_balls_in_worker)
                await asyncio.gather(*readers)
            finally:
                for r in readers:
                    if not r.done():
                        r.cancel()
                await asyncio.gather(*readers, return_exceptions=True)

            expected = list(range(1, num_live_balls + 1))
            total_received = sum(len(seqs) for seqs in received_seqs)
            missing_count = sum(len(set(expected) - set(seqs)) for seqs in received_seqs)
            duplicate_count = sum(len(seqs) - len(set(seqs)) for seqs in received_seqs)

            assert total_received == num_clients * num_live_balls
            assert missing_count == 0
            assert duplicate_count == 0
            for seqs in received_seqs:
                assert seqs == expected

            lat_sorted = sorted(latencies_ms)
            n = len(lat_sorted)
            p50_ms = statistics.median(lat_sorted)
            p95_ms = lat_sorted[min(n - 1, int(0.95 * (n - 1)))]
            p99_ms = lat_sorted[min(n - 1, int(0.99 * (n - 1)))]
            max_ms = lat_sorted[-1]
            for s in sorted(latencies_by_seq):
                sv = sorted(latencies_by_seq[s])
                print(f"[WS_SEQ_{s}] min={sv[0]:.1f}ms p50={sv[len(sv)//2]:.1f}ms max={sv[-1]:.1f}ms", flush=True)
            print(
                f"\n[WS_LOAD_METRICS] clients={num_clients} sent={num_live_balls} "
                f"expected_deliveries={num_clients * num_live_balls} received={total_received} "
                f"missing={missing_count} duplicates={duplicate_count} "
                f"p50_ms={p50_ms:.2f} p95_ms={p95_ms:.2f} p99_ms={p99_ms:.2f} max_ms={max_ms:.2f}"
            )
            assert p99_ms < 1000.0

            # Simultaneous reconnect-with-replay for 15 clients while balls 11..14 commit
            reconnect_count = 15
            await asyncio.gather(*(ws.close() for ws in sockets[:reconnect_count]))
            for _ in range(4):
                await run_in_threadpool(_submit_ball_sync, 1)

            reconnected = await asyncio.gather(
                *[
                    websockets.connect(
                        f"ws://127.0.0.1:{port}/ws?matchId={fx['code']}&since={num_live_balls}"
                    )
                    for _ in range(reconnect_count)
                ]
            )
            try:
                replay_seqs: list[list[int]] = [[] for _ in range(reconnect_count)]

                async def _drain_reconnected(idx: int, ws, target: int) -> None:
                    while not replay_seqs[idx] or replay_seqs[idx][-1] < target:
                        raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                        msg = json.loads(raw)
                        if msg.get("type") == "ball":
                            replay_seqs[idx].append(int(msg["seq"]))

                rec_tasks = [
                    asyncio.create_task(_drain_reconnected(i, ws, 15))
                    for i, ws in enumerate(reconnected)
                ]
                await asyncio.sleep(0.15)
                await run_in_threadpool(_submit_ball_sync, 2)
                await asyncio.gather(*rec_tasks)

                for seqs in replay_seqs:
                    assert seqs == [11, 12, 13, 14, 15]
            finally:
                await asyncio.gather(*(ws.close() for ws in reconnected), return_exceptions=True)
        finally:
            await asyncio.gather(*(ws.close() for ws in sockets), return_exceptions=True)
    finally:
        pub.close()
        server.should_exit = True
        server_thread.join(timeout=8.0)
        sock.close()
