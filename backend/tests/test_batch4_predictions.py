"""Batch 4 prediction engine and live leaderboard tests.

Runs against disposable ``krikbuzz_batch4_test`` PostgreSQL database and
unique per-test Redis channels. Never touches the development database.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import secrets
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

from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.db.session import get_db
from app.main import create_app
from app.models import Ball, Innings, Prediction, User
from app.repositories import PredictionRepository, UserRepository
from app.services.auth_service import build_auth_service
from app.services.errors import DuplicatePredictionError
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.prediction_service import (
    build_prediction_service,
    calculate_prediction_points,
    runs_to_db_bucket,
)
from app.services.realtime import RealtimeHub, SyncRedisBallPublisher
from app.services.redis_client import RedisConnectionManager
from app.services.scoring_service import (
    DeliveryInput,
    PenaltyInput,
    build_scoring_service,
)
from app.services.squad_service import build_squad_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_batch4_test"
TEST_SECRET = secrets.token_urlsafe(48)


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def b4_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"PostgreSQL unavailable; batch4 tests skipped. ({exc.orig})")
        raise

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = _url_string(_url_for(TEST_DB_NAME))
    engine = create_engine(_url_string(_url_for(TEST_DB_NAME)), pool_size=10, max_overflow=10)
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
def b4_factory(b4_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    return sessionmaker(bind=b4_engine, expire_on_commit=False)


def _configure_app(factory, *, redis_url: str | None = None):
    test_app = create_app()
    if redis_url is not None:
        test_app.state.redis_manager = RedisConnectionManager(redis_url)
    test_app.state.realtime = RealtimeHub(
        test_app.state.redis_manager,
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


def _seed_match(factory, *, overs_limit: int = 20, target_runs: int | None = None, create_inn2: bool = False):
    db = factory()
    try:
        tag = uuid.uuid4().hex[:10]
        team_svc = build_team_service(db)
        team_a = team_svc.create_team(name=f"TA {tag}", short_name=f"AA{tag[:6]}")
        team_b = team_svc.create_team(name=f"TB {tag}", short_name=f"BB{tag[:6]}")

        player_svc = build_player_service(db)
        pa = [player_svc.create_player(team_id=team_a.id, name=f"PA{i}-{tag}") for i in range(11)]
        pb = [player_svc.create_player(team_id=team_b.id, name=f"PB{i}-{tag}") for i in range(3)]

        match = build_match_service(db).create_match(
            external_code=f"b4-{tag}",
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            overs_limit=overs_limit,
        )

        squad_svc = build_squad_service(db)
        for p in pa + pb:
            squad_svc.add_squad_member(match_id=match.id, player_id=p.id)

        inn_svc = build_innings_service(db)
        inn1 = inn_svc.create_innings(
            match_id=match.id,
            batting_team_id=team_a.id,
            bowling_team_id=team_b.id,
            target_runs=target_runs,
        ).innings
        inn2 = None
        if create_inn2:
            inn2 = inn_svc.create_innings(
                match_id=match.id,
                batting_team_id=team_b.id,
                bowling_team_id=team_a.id,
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


def _create_user(factory, *, role: str = "fan", name: str = "Fan"):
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


def _delivery(factory, fx, *, runs=0, wides=0, noballs=0, byes=0, leg_byes=0, wicket=False, batter_idx=0, non_striker_idx=1, publisher=None):
    db = factory()
    try:
        svc = build_scoring_service(db, publisher=publisher)
        return svc.submit_delivery(
            fx["match"].id,
            DeliveryInput(
                innings_id=fx["inn1"].id,
                batter_id=fx["pa"][batter_idx].id,
                non_striker_id=fx["pa"][non_striker_idx].id,
                bowler_id=fx["pb"][0].id,
                runs_batter=runs,
                extras_wides=wides,
                extras_noballs=noballs,
                extras_byes=byes,
                extras_leg_byes=leg_byes,
                wicket_type="bowled" if wicket else None,
                player_out_id=fx["pa"][batter_idx].id if wicket else None,
            ),
        )
    finally:
        db.close()


def _penalty(factory, fx, *, team_id: int, runs: int = 5, publisher=None):
    db = factory()
    try:
        svc = build_scoring_service(db, publisher=publisher)
        return svc.submit_penalty(
            fx["match"].id,
            PenaltyInput(
                innings_id=fx["inn1"].id,
                scoring_team_id=team_id,
                penalty_runs=runs,
            ),
        )
    finally:
        db.close()


# ================================================================ A. Authorization
def test_prediction_authorization_and_public_leaderboard(b4_factory):
    fx = _seed_match(b4_factory)
    _, fan_headers = _create_user(b4_factory, role="fan", name="Ravi")
    _, admin_headers = _create_user(b4_factory, role="admin", name="Admin")
    app = _configure_app(b4_factory)

    with TestClient(app) as client:
        url = f"/api/matches/{fx['code']}/predictions"
        payload = {"innings": 1, "over": 1, "bucket": "6-10"}

        # Unauthenticated rejected
        assert client.post(url, json=payload).status_code == 401
        # Admin rejected (must not bypass fan role)
        admin_resp = client.post(url, json=payload, headers=admin_headers)
        assert admin_resp.status_code == 403
        # Fan accepted
        fan_resp = client.post(url, json=payload, headers=fan_headers)
        assert fan_resp.status_code == 201
        assert fan_resp.json()["status"] == "open"
        assert fan_resp.json()["bucket"] == "6-10"

        # Public leaderboard works without authentication
        lb = client.get(f"/api/matches/{fx['code']}/leaderboard")
        assert lb.status_code == 200
        assert len(lb.json()["entries"]) == 1


# ================================================================ B. Validation
def test_prediction_validation_rules(b4_factory):
    fx = _seed_match(b4_factory, overs_limit=2)
    fx_other = _seed_match(b4_factory, create_inn2=True)
    _, fan1_headers = _create_user(b4_factory, role="fan", name="F1")
    _, fan2_headers = _create_user(b4_factory, role="fan", name="F2")
    _, fan3_headers = _create_user(b4_factory, role="fan", name="F3")
    app = _configure_app(b4_factory)

    with TestClient(app) as client:
        url = f"/api/matches/{fx['code']}/predictions"

        # Valid buckets
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "0-5"}, headers=fan1_headers).status_code == 201
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "6-10"}, headers=fan2_headers).status_code == 201
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "11+"}, headers=fan3_headers).status_code == 201

        # Invalid bucket, over, innings
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "12-20"}, headers=fan1_headers).status_code == 422
        assert client.post(url, json={"innings": 1, "over": 0, "bucket": "0-5"}, headers=fan1_headers).status_code == 422
        assert client.post(url, json={"innings": 0, "over": 1, "bucket": "0-5"}, headers=fan1_headers).status_code == 422
        assert client.post(url, json={"innings": 5, "over": 1, "bucket": "0-5"}, headers=fan1_headers).status_code == 422
        # Innings 2 exists on fx_other, not on fx
        assert client.post(url, json={"innings": 2, "over": 1, "bucket": "0-5"}, headers=fan1_headers).status_code == 422
        # Future over before over 1 starts
        assert client.post(url, json={"innings": 1, "over": 2, "bucket": "0-5"}, headers=fan1_headers).status_code == 422
        # Nonexistent match
        assert client.post("/api/matches/missing/predictions", json={"innings": 1, "over": 1, "bucket": "0-5"}, headers=fan1_headers).status_code == 404

        # Standalone penalty before first delivery must NOT start over 1
        _penalty(b4_factory, fx, team_id=fx["team_a"].id, runs=5)
        _, fan4_headers = _create_user(b4_factory, role="fan", name="F4")
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "6-10"}, headers=fan4_headers).status_code == 201

        # First delivery (even a wide) starts over 1 -> over 1 rejected, over 2 eligible
        _delivery(b4_factory, fx, wides=1)
        _, fan5_headers = _create_user(b4_factory, role="fan", name="F5")
        started_resp = client.post(url, json={"innings": 1, "over": 1, "bucket": "0-5"}, headers=fan5_headers)
        assert started_resp.status_code == 422
        assert "already started" in started_resp.json()["detail"]

        # Future over 3 rejected while over 2 is next eligible
        assert client.post(url, json={"innings": 1, "over": 3, "bucket": "0-5"}, headers=fan5_headers).status_code == 422
        # Over 2 accepted
        assert client.post(url, json={"innings": 1, "over": 2, "bucket": "6-10"}, headers=fan5_headers).status_code == 201

        # Complete over 1 (6 legal balls); over 1 is now past
        for _ in range(6):
            _delivery(b4_factory, fx, runs=1)
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "0-5"}, headers=fan1_headers).status_code == 422

        # Over > overs_limit (3 > 2) rejected
        assert client.post(url, json={"innings": 1, "over": 3, "bucket": "0-5"}, headers=fan1_headers).status_code == 422


# ================================================================ C. Duplicate prevention
def test_prediction_duplicate_and_concurrent_duplicate_prevention(b4_factory):
    fx = _seed_match(b4_factory)
    fan1, fan1_headers = _create_user(b4_factory, role="fan", name="F1")
    _, fan2_headers = _create_user(b4_factory, role="fan", name="F2")
    app = _configure_app(b4_factory)

    with TestClient(app) as client:
        url = f"/api/matches/{fx['code']}/predictions"
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "0-5"}, headers=fan1_headers).status_code == 201
        # Same user duplicate -> 409
        dup = client.post(url, json={"innings": 1, "over": 1, "bucket": "6-10"}, headers=fan1_headers)
        assert dup.status_code == 409
        # Different user -> 201
        assert client.post(url, json={"innings": 1, "over": 1, "bucket": "11+"}, headers=fan2_headers).status_code == 201

    # Concurrent duplicate submissions by fan3 on over 2 (once over 1 starts)
    _delivery(b4_factory, fx, runs=1)
    fan3, _ = _create_user(b4_factory, role="fan", name="F3")

    def _submit_for_fan3():
        db = b4_factory()
        try:
            svc = build_prediction_service(db)
            return svc.submit_prediction(
                user_id=fan3.id,
                external_code=fx["code"],
                innings_no=1,
                over_number=2,
                bucket="6-10",
            )
        finally:
            db.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(_submit_for_fan3), pool.submit(_submit_for_fan3)]
        outcomes = []
        errors = []
        for f in futs:
            try:
                outcomes.append(f.result())
            except DuplicatePredictionError as exc:
                errors.append(exc)

    assert len(outcomes) == 1
    assert len(errors) == 1


# ================================================================ D. Locking & Concurrency
def test_prediction_locking_on_first_delivery_and_concurrent_race(b4_factory):
    fx = _seed_match(b4_factory)
    fan1, _ = _create_user(b4_factory, role="fan", name="F1")

    db = b4_factory()
    try:
        p = build_prediction_service(db).submit_prediction(
            user_id=fan1.id,
            external_code=fx["code"],
            innings_no=1,
            over_number=1,
            bucket="6-10",
        )
        assert p.status == "open"
    finally:
        db.close()

    # First delivery transitions open prediction -> locked
    _delivery(b4_factory, fx, runs=2)

    db = b4_factory()
    try:
        row = PredictionRepository(db).get_by_user_innings_over(fan1.id, fx["inn1"].id, 1)
        assert row is not None and row.status == "locked" and row.locked_at is not None
    finally:
        db.close()

    # Concurrent race between prediction on over 2 and first delivery of over 2
    # Complete over 1 first (5 more legal balls)
    for _ in range(5):
        _delivery(b4_factory, fx, runs=1)

    fan2, _ = _create_user(b4_factory, role="fan", name="F2")

    def _race_predict():
        s = b4_factory()
        try:
            return build_prediction_service(s).submit_prediction(
                user_id=fan2.id,
                external_code=fx["code"],
                innings_no=1,
                over_number=2,
                bucket="0-5",
            )
        finally:
            s.close()

    def _race_first_ball():
        s = b4_factory()
        try:
            return build_scoring_service(s).submit_delivery(
                fx["match"].id,
                DeliveryInput(
                    innings_id=fx["inn1"].id,
                    batter_id=fx["pa"][0].id,
                    non_striker_id=fx["pa"][1].id,
                    bowler_id=fx["pb"][0].id,
                    runs_batter=4,
                ),
            )
        finally:
            s.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fut_p = pool.submit(_race_predict)
        fut_b = pool.submit(_race_first_ball)
        delivery_res = fut_b.result()
        assert delivery_res.ball.over_number == 2
        pred_accepted = False
        try:
            fut_p.result()
            pred_accepted = True
        except ValueError:
            pred_accepted = False

    db = b4_factory()
    try:
        row2 = PredictionRepository(db).get_by_user_innings_over(fan2.id, fx["inn1"].id, 2)
        if pred_accepted:
            # Prediction won lock first -> must already be locked by the subsequent first delivery
            assert row2 is not None and row2.status == "locked"
        else:
            # First delivery won lock first -> prediction was rejected
            assert row2 is None
    finally:
        db.close()


# ================================================================ E. Scoring & Cricket Rules
def test_point_calculation_and_bucket_mapping():
    assert runs_to_db_bucket(0) == 1 and runs_to_db_bucket(5) == 1
    assert runs_to_db_bucket(6) == 2 and runs_to_db_bucket(10) == 2
    assert runs_to_db_bucket(11) == 3 and runs_to_db_bucket(36) == 3

    assert calculate_prediction_points(1, 1) == 10
    assert calculate_prediction_points(2, 2) == 10
    assert calculate_prediction_points(3, 3) == 10
    assert calculate_prediction_points(1, 2) == 3
    assert calculate_prediction_points(2, 1) == 3
    assert calculate_prediction_points(2, 3) == 3
    assert calculate_prediction_points(3, 2) == 3
    assert calculate_prediction_points(1, 3) == 0
    assert calculate_prediction_points(3, 1) == 0


def test_over_settlement_with_wides_noballs_byes_legbyes_and_penalties(b4_factory):
    fx = _seed_match(b4_factory)
    u_exact, _ = _create_user(b4_factory, role="fan", name="Exact")
    u_adj, _ = _create_user(b4_factory, role="fan", name="Adjacent")
    u_miss, _ = _create_user(b4_factory, role="fan", name="Miss")

    db = b4_factory()
    try:
        ps = build_prediction_service(db)
        ps.submit_prediction(user_id=u_exact.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="6-10")
        ps.submit_prediction(user_id=u_adj.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="11+")
        ps.submit_prediction(user_id=u_miss.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="0-5")
    finally:
        db.close()

    # Wait: let's target actual runs = 8 ("6-10" = bucket 2):
    # - 1 wide (1 run, 0 legal)
    # - 1 no-ball (1 run, 0 legal)
    # - 1 bye (1 run, 1 legal)
    # - 1 leg-bye (1 run, 1 legal)
    # - 1 batting-side penalty (4 runs, 0 legal)
    # - 1 fielding-side penalty (5 runs, 0 legal -> MUST NOT count!)
    # - 4 legal dots (0 runs, 4 legal)
    # Total deliveries = 8 (delivery_number_in_over reaches 6 on ball 6, only 4 legal -> must NOT settle yet!)
    _delivery(b4_factory, fx, wides=1)
    _delivery(b4_factory, fx, noballs=1)
    _delivery(b4_factory, fx, byes=1)
    _delivery(b4_factory, fx, leg_byes=1)
    _penalty(b4_factory, fx, team_id=fx["team_a"].id, runs=4)  # batting-side
    _penalty(b4_factory, fx, team_id=fx["team_b"].id, runs=5)  # fielding-side
    _delivery(b4_factory, fx, runs=0)  # legal #3, ordinal 5
    _delivery(b4_factory, fx, runs=0)  # legal #4, ordinal 6! Must NOT settle!

    db = b4_factory()
    try:
        p_check = PredictionRepository(db).get_by_user_innings_over(u_exact.id, fx["inn1"].id, 1)
        assert p_check.status == "locked"  # NOT scored at ordinal 6 when only 4 legal balls!
    finally:
        db.close()

    _delivery(b4_factory, fx, runs=0)  # legal #5
    _delivery(b4_factory, fx, runs=0)  # legal #6 -> over completes with 1+1+1+1+4 = 8 runs ("6-10")!

    db = b4_factory()
    try:
        repo = PredictionRepository(db)
        p_e = repo.get_by_user_innings_over(u_exact.id, fx["inn1"].id, 1)
        p_a = repo.get_by_user_innings_over(u_adj.id, fx["inn1"].id, 1)
        p_m = repo.get_by_user_innings_over(u_miss.id, fx["inn1"].id, 1)
        # u_exact predicted 6-10 (2) vs actual 6-10 (2) -> 10 pts
        assert p_e.status == "scored" and p_e.actual_bucket == 2 and p_e.points_awarded == 10
        # u_adj predicted 11+ (3) vs actual 6-10 (2) -> 3 pts
        assert p_a.status == "scored" and p_a.actual_bucket == 2 and p_a.points_awarded == 3
        # u_miss predicted 0-5 (1) vs actual 6-10 (2) -> 3 pts (wait: 1 vs 2 is adjacent! Let's also verify 0 pts with 11+ vs 0-5 below)
        assert p_m.status == "scored" and p_m.actual_bucket == 2 and p_m.points_awarded == 3
    finally:
        db.close()

    # Over 2: 12 runs ("11+" = bucket 3); user predicts "0-5" (1) -> 0 pts
    u_zero, _ = _create_user(b4_factory, role="fan", name="Zero")
    db = b4_factory()
    try:
        build_prediction_service(db).submit_prediction(
            user_id=u_zero.id, external_code=fx["code"], innings_no=1, over_number=2, bucket="0-5"
        )
    finally:
        db.close()

    for runs in (6, 6, 0, 0, 0, 0):
        _delivery(b4_factory, fx, runs=runs)

    db = b4_factory()
    try:
        p_z = PredictionRepository(db).get_by_user_innings_over(u_zero.id, fx["inn1"].id, 2)
        assert p_z.status == "scored" and p_z.actual_bucket == 3 and p_z.points_awarded == 0
    finally:
        db.close()


def test_innings_ending_scenarios_settle_partial_overs(b4_factory):
    # Scenario 1: Target chased mid-over (legal_balls=2 in over 1)
    fx_chase = _seed_match(b4_factory, target_runs=10)
    fan1, _ = _create_user(b4_factory, role="fan", name="ChaseFan")
    db = b4_factory()
    try:
        build_prediction_service(db).submit_prediction(
            user_id=fan1.id, external_code=fx_chase["code"], innings_no=1, over_number=1, bucket="11+"
        )
    finally:
        db.close()

    _delivery(b4_factory, fx_chase, runs=6)
    _delivery(b4_factory, fx_chase, runs=6)  # total=12 >= target 10 -> innings completes & over 1 settles!

    db = b4_factory()
    try:
        inn = db.scalar(select(Innings).where(Innings.id == fx_chase["inn1"].id))
        assert inn.status == "completed"
        p = PredictionRepository(db).get_by_user_innings_over(fan1.id, fx_chase["inn1"].id, 1)
        assert p.status == "scored" and p.actual_bucket == 3 and p.points_awarded == 10
    finally:
        db.close()

    # Scenario 2: 10 wickets all-out mid-over
    fx_allout = _seed_match(b4_factory)
    # 1 complete over (6 dots), then predict over 2, take 10 wickets across over 1 & over 2
    for i in range(6):
        _delivery(b4_factory, fx_allout, wicket=True, batter_idx=i, non_striker_idx=10)
    fan2, _ = _create_user(b4_factory, role="fan", name="AllOutFan")
    db = b4_factory()
    try:
        build_prediction_service(db).submit_prediction(
            user_id=fan2.id, external_code=fx_allout["code"], innings_no=1, over_number=2, bucket="0-5"
        )
    finally:
        db.close()

    for i in range(6, 10):
        _delivery(b4_factory, fx_allout, wicket=True, batter_idx=i, non_striker_idx=10)  # 10th wicket on 2.4!

    db = b4_factory()
    try:
        inn = db.scalar(select(Innings).where(Innings.id == fx_allout["inn1"].id))
        assert inn.status == "completed"
        p2 = PredictionRepository(db).get_by_user_innings_over(fan2.id, fx_allout["inn1"].id, 2)
        assert p2.status == "scored" and p2.actual_bucket == 1 and p2.points_awarded == 10
    finally:
        db.close()


# ================================================================ F. Settlement idempotency & recovery
def test_settlement_idempotency_and_failure_recovery(b4_factory, monkeypatch):
    fx = _seed_match(b4_factory)
    fan, _ = _create_user(b4_factory, role="fan", name="RetryFan")
    db = b4_factory()
    try:
        build_prediction_service(db).submit_prediction(
            user_id=fan.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="0-5"
        )
    finally:
        db.close()

    for _ in range(5):
        _delivery(b4_factory, fx, runs=0)

    # Simulate settlement failure on the 6th legal ball
    def _boom(*args, **kwargs):
        raise RuntimeError("simulated settlement failure")

    monkeypatch.setattr(PredictionRepository, "lock_unsettled_for_over", _boom)
    sixth = _delivery(b4_factory, fx, runs=1)
    monkeypatch.undo()

    # Ball MUST remain committed despite settlement failure!
    db = b4_factory()
    try:
        ball = db.scalar(select(Ball).where(Ball.id == sixth.ball.id))
        assert ball is not None and ball.sequence_no == 6
        p = PredictionRepository(db).get_by_user_innings_over(fan.id, fx["inn1"].id, 1)
        assert p.status == "locked"  # not yet scored due to failure

        # Retry recovery succeeds cleanly
        ps = build_prediction_service(db)
        settled = ps.settle_pending_for_match(fx["match"].id)
        assert len(settled) == 1
        p_after = PredictionRepository(db).get_by_user_innings_over(fan.id, fx["inn1"].id, 1)
        assert p_after.status == "scored" and p_after.points_awarded == 10
        first_scored_at = p_after.scored_at

        # Repeated settlement is idempotent (no duplicate points, scored_at unchanged)
        assert ps.settle_pending_for_match(fx["match"].id) == []
        db.refresh(p_after)
        assert p_after.points_awarded == 10 and p_after.scored_at == first_scored_at
    finally:
        db.close()


# ================================================================ G. Leaderboard
def test_leaderboard_ranking_ties_pagination_and_privacy(b4_factory):
    fx = _seed_match(b4_factory)
    u1, _ = _create_user(b4_factory, role="fan", name="Alice")
    u2, _ = _create_user(b4_factory, role="fan", name="Bob")
    u3, _ = _create_user(b4_factory, role="fan", name="Charlie")

    app = _configure_app(b4_factory)
    with TestClient(app) as client:
        # Empty leaderboard
        empty = client.get(f"/api/matches/{fx['code']}/leaderboard")
        assert empty.status_code == 200
        assert empty.json()["entries"] == []
        assert empty.json()["meta"] == {"page": 1, "page_size": 20, "total": 0}

        # Submit predictions for over 1 (u1 & u2 exact "0-5" -> 10 pts each; u3 "6-10" -> 3 pts)
        db = b4_factory()
        try:
            ps = build_prediction_service(db)
            ps.submit_prediction(user_id=u1.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="0-5")
            ps.submit_prediction(user_id=u2.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="0-5")
            ps.submit_prediction(user_id=u3.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="6-10")
        finally:
            db.close()

        for _ in range(6):
            _delivery(b4_factory, fx, runs=0)

        lb = client.get(f"/api/matches/{fx['code']}/leaderboard")
        assert lb.status_code == 200
        entries = lb.json()["entries"]
        assert len(entries) == 3
        # Tied at 10 points -> both rank 1, deterministic user_id order; Charlie is rank 3 with 3 points
        assert [e["rank"] for e in entries] == [1, 1, 3]
        assert [e["points"] for e in entries] == [10, 10, 3]
        assert [e["user_id"] for e in entries[:2]] == sorted([u1.id, u2.id])
        assert entries[0]["exact_hits"] == 1 and entries[0]["total_predictions"] == 1
        assert entries[2]["adjacent_hits"] == 1
        # Never expose email or password fields
        for e in entries:
            assert "email" not in e and "password" not in e and "password_hash" not in e

        # Pagination
        p1 = client.get(f"/api/matches/{fx['code']}/leaderboard?limit=2&offset=0").json()
        p2 = client.get(f"/api/matches/{fx['code']}/leaderboard?limit=2&offset=2").json()
        assert len(p1["entries"]) == 2 and p1["meta"] == {"page": 1, "page_size": 2, "total": 3}
        assert len(p2["entries"]) == 1 and p2["entries"][0]["rank"] == 3
        assert p2["meta"] == {"page": 2, "page_size": 2, "total": 3}

        # Soft-deleted match returns 404
        db = b4_factory()
        try:
            m = build_match_service(db).get_match(fx["match"].id)
            m.deleted_at = text("now()")
            db.commit()
        finally:
            db.close()
        assert client.get(f"/api/matches/{fx['code']}/leaderboard").status_code == 404


# ================================================================ H. WebSocket integration
def test_ws_prediction_and_leaderboard_broadcast_and_redis_failure_safety(b4_factory):
    # Skip cleanly if local Redis isn't reachable.
    async def _ping():
        c = aioredis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            await c.ping()
        finally:
            await c.aclose()

    try:
        asyncio.run(_ping())
    except Exception as exc:
        pytest.skip(f"Redis unavailable; WS prediction test skipped. ({exc})")

    fx = _seed_match(b4_factory)
    fx_other = _seed_match(b4_factory)
    fan, _ = _create_user(b4_factory, role="fan", name="WSFan")

    db = b4_factory()
    try:
        build_prediction_service(db).submit_prediction(
            user_id=fan.id, external_code=fx["code"], innings_no=1, over_number=1, bucket="6-10"
        )
    finally:
        db.close()

    app = _configure_app(b4_factory)
    with TestClient(app) as client:
        with (
            client.websocket_connect(f"/ws?matchId={fx['code']}") as ws,
            client.websocket_connect(f"/ws?matchId={fx_other['code']}") as ws_other,
        ):
            for _ in range(6):
                _delivery(b4_factory, fx, runs=1)  # 6 runs -> "6-10"

            received_types = []
            ball_seqs = []
            settled_msg = None
            lb_msg = None
            for _ in range(8):
                frame = ws.receive_json()
                received_types.append(frame["type"])
                if frame["type"] == "ball":
                    ball_seqs.append(frame["seq"])
                elif frame["type"] == "prediction_settled":
                    settled_msg = frame
                elif frame["type"] == "leaderboard_update":
                    lb_msg = frame

            assert ball_seqs == [1, 2, 3, 4, 5, 6]
            assert settled_msg is not None
            assert settled_msg["match_id"] == fx["code"]
            assert settled_msg["innings"] == 1 and settled_msg["over"] == 1
            assert settled_msg["actual_runs"] == 6 and settled_msg["actual_bucket"] == "6-10"
            assert settled_msg["results"][0]["points"] == 10

            assert lb_msg is not None
            assert lb_msg["match_id"] == fx["code"]
            assert lb_msg["entries"][0]["user_id"] == fan.id
            assert lb_msg["entries"][0]["points"] == 10

            # Confirm ws_other did NOT receive fx's prediction/leaderboard events
            ws_other.send_text("ping")
            assert ws_other.receive_json() == {"type": "pong"}

    # Verify Redis failure during settlement does NOT lose persisted points in PG
    fx2 = _seed_match(b4_factory)
    fan2, _ = _create_user(b4_factory, role="fan", name="ResilientFan")
    db = b4_factory()
    try:
        build_prediction_service(db).submit_prediction(
            user_id=fan2.id, external_code=fx2["code"], innings_no=1, over_number=1, bucket="0-5"
        )
    finally:
        db.close()

    bad_pub = SyncRedisBallPublisher("redis://127.0.0.1:1/0")
    try:
        for _ in range(6):
            _delivery(b4_factory, fx2, runs=0, publisher=bad_pub.publish)
    finally:
        bad_pub.close()

    db = b4_factory()
    try:
        p2 = PredictionRepository(db).get_by_user_innings_over(fan2.id, fx2["inn1"].id, 1)
        assert p2.status == "scored" and p2.points_awarded == 10
        lb2 = build_prediction_service(db).get_leaderboard(fx2["code"])
        assert lb2.entries[0].points == 10
    finally:
        db.close()


def test_get_my_predictions_returns_only_requesting_fan_predictions_and_blocks_admin(b4_factory):
    """GET /api/matches/{code}/predictions restores locked predictions after reload cleanly."""
    fx = _seed_match(b4_factory)
    fan_a, headers_a = _create_user(b4_factory, role="fan", name="Fan A")
    fan_b, headers_b = _create_user(b4_factory, role="fan", name="Fan B")
    _, admin_headers = _create_user(b4_factory, role="admin", name="Admin User")

    app = _configure_app(b4_factory)
    with TestClient(app) as client:
        assert client.get(f"/api/matches/{fx['code']}/predictions").status_code == 401
        assert (
            client.get(f"/api/matches/{fx['code']}/predictions", headers=admin_headers).status_code
            == 403
        )
        assert (
            client.get("/api/matches/missing-code/predictions", headers=headers_a).status_code
            == 404
        )

        # Submit predictions for Fan A (over 1) and Fan B (over 2)
        p_a = client.post(
            f"/api/matches/{fx['code']}/predictions",
            headers=headers_a,
            json={"innings": 1, "over": 1, "bucket": "6-10"},
        )
        assert p_a.status_code == 201
        _delivery(b4_factory, fx, runs=1)
        p_b = client.post(
            f"/api/matches/{fx['code']}/predictions",
            headers=headers_b,
            json={"innings": 1, "over": 2, "bucket": "0-5"},
        )
        assert p_b.status_code == 201

        res_a = client.get(f"/api/matches/{fx['code']}/predictions", headers=headers_a)
        assert res_a.status_code == 200
        assert res_a.json()["predictions"] == [
            {
                "innings": 1,
                "over": 1,
                "bucket": "6-10",
                "status": "locked",
                "points": 0,
                "actual_bucket": None,
            }
        ]
        res_b = client.get(f"/api/matches/{fx['code']}/predictions", headers=headers_b)
        assert res_b.status_code == 200
        assert [p["over"] for p in res_b.json()["predictions"]] == [2]
