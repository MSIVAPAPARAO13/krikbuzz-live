"""Batch 2 scoring engine tests: deliveries, sequences, scoreboard, APIs.

Runs against disposable ``krikbuzz_batch2_test`` PostgreSQL database.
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
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.api.deps import (
    get_auth_service,
    get_innings_service,
    get_match_service,
    get_scoring_service,
    get_squad_service,
    get_user_repository,
)
from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.main import app
from app.models import User
from app.repositories import BallRepository, UserRepository
from app.services.auth_service import build_auth_service
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.scoring_service import (
    DeliveryInput,
    PenaltyInput,
    build_scoring_service,
    overs_display,
)
from app.services.simulator import (
    acquire_simulator_lock,
    release_simulator_lock,
    run_demo_simulator,
)
from app.services.squad_service import build_squad_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_batch2_test"
TEST_SECRET = secrets.token_urlsafe(48)


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def b2_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"PostgreSQL unavailable; batch2 tests skipped. ({exc.orig})")
        raise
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


def _lambda_scoring(db):
    from app.services.scoring_service import build_scoring_service as _bss
    return lambda: _bss(db)


@pytest.fixture()
def b2_session(b2_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    factory = sessionmaker(bind=b2_engine, expire_on_commit=False)
    db = factory()

    def _m(): return build_match_service(db)
    def _sq(): return build_squad_service(db)
    def _in(): return build_innings_service(db)
    def _au(): return build_auth_service(db)
    def _sc(): return build_scoring_service(db)
    def _ur(): return UserRepository(db)

    app.dependency_overrides[get_match_service] = _m
    app.dependency_overrides[get_squad_service] = _sq
    app.dependency_overrides[get_innings_service] = _in
    app.dependency_overrides[get_auth_service] = _au
    app.dependency_overrides[get_scoring_service] = _sc
    app.dependency_overrides[get_user_repository] = _ur
    yield db
    app.dependency_overrides.clear()
    db.rollback()
    db.close()


@pytest.fixture()
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


def _email():
    return f"admin-{uuid.uuid4().hex[:10]}@example.com"


def _make_teams(db):
    tag = uuid.uuid4().hex[:10]
    svc = build_team_service(db)
    return (
        svc.create_team(name=f"TA {tag}", short_name=f"AA{tag[:6]}"),
        svc.create_team(name=f"TB {tag}", short_name=f"BB{tag[:6]}"),
    )


def _make_players(db, team, count=3):
    svc = build_player_service(db)
    return [svc.create_player(team_id=team.id, name=f"P{uuid.uuid4().hex[:8]}") for _ in range(count)]


def _make_match(db, team_a, team_b):
    svc = build_match_service(db)
    return svc.create_match(
        external_code=f"b2-{uuid.uuid4().hex[:10]}",
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )


def _add_squad(db, match_id, team, players):
    svc = build_squad_service(db)
    for p in players:
        svc.add_squad_member(match_id=match_id, player_id=p.id)


def _add_innings(db, match_id, batting_id, bowling_id):
    svc = build_innings_service(db)
    return svc.create_innings(match_id=match_id, batting_team_id=batting_id, bowling_team_id=bowling_id)


def _delivery(innings_id, batter_id, non_striker_id, bowler_id, **kwargs) -> DeliveryInput:
    return DeliveryInput(
        innings_id=innings_id,
        batter_id=batter_id,
        non_striker_id=non_striker_id,
        bowler_id=bowler_id,
        **kwargs,
    )


def _admin_headers(db):
    result = build_auth_service(db).signup(_email(), "password123", "Admin")
    user = UserRepository(db).get_by_id(result.id)
    user.role = "admin"
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def _fan_headers(db):
    result = build_auth_service(db).signup(_email(), "password123", "Fan")
    return {"Authorization": f"Bearer {create_access_token(result.id)}"}


# ================================================================ overs_display
def test_overs_display_correctness():
    assert overs_display(0) == "0.0"
    assert overs_display(1) == "0.1"
    assert overs_display(5) == "0.5"
    assert overs_display(6) == "1.0"
    assert overs_display(8) == "1.2"
    assert overs_display(14) == "2.2"


# ================================================================ delivery service
def test_valid_delivery_types_and_sequence_monotonicity(b2_session):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 3)
    pb = _make_players(b2_session, team_b, 2)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings_result = _add_innings(b2_session, match.id, team_a.id, team_b.id)
    innings_id = innings_result.innings.id
    svc = build_scoring_service(b2_session)

    # Dot ball
    r1 = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id))
    assert r1.ball.total_runs == 0 and r1.ball.is_legal is True and r1.ball.over_number == 1
    assert r1.ball.delivery_number_in_over == 1
    # Single
    r2 = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=1))
    assert r2.ball.total_runs == 1 and r2.ball.sequence_no > r1.ball.sequence_no
    # Double and triple
    r_two = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=2))
    r_three = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=3))
    assert r_two.ball.total_runs == 2 and r_three.ball.total_runs == 3
    # Four and Six
    r4 = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=4))
    r6 = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=6))
    assert r4.ball.total_runs == 4 and r6.ball.total_runs == 6
    # Six legal balls completed over 1; next delivery enters over 2
    assert r6.ball.over_number == 1 and r6.ball.delivery_number_in_over == 6
    # Wide (ordinal increments, not legal, not faced)
    rw = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_wides=1))
    assert rw.ball.is_legal is False and rw.ball.batter_faced is False
    assert rw.ball.over_number == 2 and rw.ball.delivery_number_in_over == 1
    # No-ball + byes (ordinal increments, not legal, batter_faced=True)
    rn = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_noballs=1, extras_byes=2))
    assert rn.ball.is_legal is False and rn.ball.batter_faced is True and rn.ball.total_runs == 3
    assert rn.ball.over_number == 2 and rn.ball.delivery_number_in_over == 2
    # Bye (legal)
    rb = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_byes=2))
    assert rb.ball.total_runs == 2 and rb.ball.runs_batter == 0 and rb.ball.is_legal is True
    assert rb.ball.delivery_number_in_over == 3
    # Leg-bye (legal)
    rlb = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_leg_byes=1))
    assert rlb.ball.total_runs == 1 and rlb.ball.runs_batter == 0 and rlb.ball.is_legal is True
    assert rlb.ball.delivery_number_in_over == 4
    # Wicket (bowled)
    rout = svc.submit_delivery(
        match.id,
        _delivery(innings_id, pa[2].id, pa[0].id, pb[0].id, wicket_type="bowled", player_out_id=pa[2].id),
    )
    assert rout.ball.dismissed is True and rout.ball.is_legal is True
    # Retired hurt (dismissed must be False)
    rh = svc.submit_delivery(
        match.id,
        _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, wicket_type="retired_hurt", player_out_id=pa[0].id),
    )
    assert rh.ball.dismissed is False
    # Retired out (dismissed must be True)
    ro = svc.submit_delivery(
        match.id,
        _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, wicket_type="retired_out", player_out_id=pa[0].id),
    )
    assert ro.ball.dismissed is True


def test_delivery_validation_errors(b2_session):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 2)
    pb = _make_players(b2_session, team_b, 1)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings_id = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings.id
    svc = build_scoring_service(b2_session)

    with pytest.raises(ValueError):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[0].id, pb[0].id))
    with pytest.raises(ValueError, match="squad"):
        svc.submit_delivery(match.id, _delivery(innings_id, 999, pa[1].id, pb[0].id))
    with pytest.raises(ValueError, match="wide"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_wides=1, runs_batter=1))
    with pytest.raises(ValueError, match="byes"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_byes=1, extras_leg_byes=1))
    with pytest.raises(ValueError, match="fielder"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id,
                                                 wicket_type="bowled", player_out_id=pa[0].id, fielder_id=pb[0].id))
    with pytest.raises(ValueError, match="fielder"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id,
                                                 wicket_type="caught", player_out_id=pa[0].id))
    with pytest.raises(ValueError, match="bowler"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pa[0].id))
    with pytest.raises(ValueError, match="bowler"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pa[1].id))
    with pytest.raises(ValueError, match="batter or non-striker"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id,
                                                 wicket_type="bowled", player_out_id=pb[0].id))
    with pytest.raises(ValueError, match="wicket_type"):
        svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id,
                                                 player_out_id=pa[0].id))


def test_sequence_rollback_on_failed_delivery(b2_session):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 2)
    pb = _make_players(b2_session, team_b, 1)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings_id = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings.id
    svc = build_scoring_service(b2_session)

    good = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=4))
    seq_before = good.ball.sequence_no

    # Force failure (bad player) so the counter rolls back
    with pytest.raises(ValueError):
        svc.submit_delivery(match.id, _delivery(innings_id, 999, pa[1].id, pb[0].id))

    # Next successful delivery must continue from seq_before
    b2_session.refresh(match)
    assert match.ball_sequence_counter == seq_before

    next_good = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=1))
    assert next_good.ball.sequence_no == seq_before + 1


# ================================================================ scoreboard
def test_scoreboard_calculations(b2_session):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 3)
    pb = _make_players(b2_session, team_b, 2)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings_id = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings.id
    svc = build_scoring_service(b2_session)

    svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=4))
    svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_wides=1))
    svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, extras_byes=2))
    svc.submit_delivery(match.id, _delivery(innings_id, pa[1].id, pa[0].id, pb[1].id, runs_batter=6))
    svc.submit_delivery(
        match.id,
        _delivery(innings_id, pa[2].id, pa[0].id, pb[0].id, wicket_type="bowled", player_out_id=pa[2].id),
    )

    sb = svc.get_scoreboard(match.id, match.external_code)
    inn = sb.innings[0]
    assert inn.legal_balls == 4  # wide is not legal
    assert inn.wickets == 1  # bowled (retired_hurt not counted)
    assert inn.runs == 4 + 1 + 2 + 6  # wide + byes included in total
    assert inn.overs == "0.4"
    assert inn.run_rate > 0


def test_scoreboard_zero_balls_handled_safely(b2_session):
    team_a, team_b = _make_teams(b2_session)
    match = _make_match(b2_session, team_a, team_b)
    svc = build_scoring_service(b2_session)
    sb = svc.get_scoreboard(match.id, match.external_code)
    assert sb.innings[0].run_rate == 0.0
    assert sb.innings[0].overs == "0.0"


# ================================================================ APIs
async def test_balls_and_scoreboard_api(client, b2_session):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 2)
    pb = _make_players(b2_session, team_b, 1)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings_id = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings.id
    svc = build_scoring_service(b2_session)
    r1 = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=4))
    r2 = svc.submit_delivery(match.id, _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, runs_batter=2))
    code = match.external_code

    # since=0 returns all
    all_balls = await client.get(f"/api/matches/{code}/balls?since=0")
    assert all_balls.status_code == 200
    assert len(all_balls.json()["balls"]) == 2

    # since=r1.sequence_no returns only r2
    since_resp = await client.get(f"/api/matches/{code}/balls?since={r1.ball.sequence_no}")
    assert since_resp.status_code == 200
    assert len(since_resp.json()["balls"]) == 1
    seqs = [b["delivery"]["sequence"] for b in since_resp.json()["balls"] if b["event"] == "delivery"]
    assert seqs == sorted(seqs)

    # Scoreboard
    sb_resp = await client.get(f"/api/matches/{code}/scoreboard")
    assert sb_resp.status_code == 200
    sb_json = sb_resp.json()
    assert sb_json["match"] == code
    inn_json = sb_json["innings"][0]
    assert inn_json["runs"] == 6
    assert inn_json["wickets"] == 0
    assert inn_json["legal_balls"] == 2
    assert inn_json["overs"] == "0.2"
    assert inn_json["run_rate"] == 18.0
    assert inn_json["extras"] == {"wides": 0, "noballs": 0, "byes": 0, "leg_byes": 0, "penalties": 0}
    assert inn_json["batters"][0]["runs"] == 6 and inn_json["batters"][0]["balls_faced"] == 2
    assert inn_json["bowlers"][0]["balls"] == 2 and inn_json["bowlers"][0]["runs_conceded"] == 6

    # Zero-ball scoreboard via HTTP
    empty_match = _make_match(b2_session, team_a, team_b)
    empty_sb = await client.get(f"/api/matches/{empty_match.external_code}/scoreboard")
    assert empty_sb.status_code == 200
    assert empty_sb.json()["innings"][0]["overs"] == "0.0"
    assert empty_sb.json()["innings"][0]["run_rate"] == 0.0

    # Missing match
    missing = await client.get("/api/matches/no-such-match/balls")
    assert missing.status_code == 404

    # Invalid since
    bad = await client.get(f"/api/matches/{code}/balls?since=-1")
    assert bad.status_code == 422


async def test_simulate_endpoint_auth(client, b2_session):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 3)
    pb = _make_players(b2_session, team_b, 2)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    _add_innings(b2_session, match.id, team_a.id, team_b.id)
    code = match.external_code
    admin = _admin_headers(b2_session)
    fan = _fan_headers(b2_session)

    no_auth = await client.post(f"/api/matches/{code}/simulate")
    fan_resp = await client.post(f"/api/matches/{code}/simulate", headers=fan)
    assert no_auth.status_code == 401
    assert fan_resp.status_code == 403

    admin_resp = await client.post(f"/api/matches/{code}/simulate", headers=admin)
    assert admin_resp.status_code == 201
    body = admin_resp.json()
    assert "sequence" in body and body["sequence"] >= 1


def test_simulator_does_not_run_at_startup(b2_session):
    import app.main as m
    # Confirm the simulator module is not imported into the lifespan or routes
    import app.services.simulator as sim_module
    import inspect
    source = inspect.getsource(m.create_app)
    assert "simulator" not in source
    assert "run_demo_simulator" not in source


# ================================================================ audit: innings_no in ball history
async def test_balls_api_second_innings_over_6_returns_innings_2_without_n_plus_1(
    client, b2_session, b2_engine
):
    from sqlalchemy import event

    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 3)
    pb = _make_players(b2_session, team_b, 3)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)

    inn1 = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings
    inn2 = _add_innings(b2_session, match.id, team_b.id, team_a.id).innings
    assert inn1.innings_no == 1 and inn2.innings_no == 2

    svc = build_scoring_service(b2_session)
    # 1 ball in innings 1
    svc.submit_delivery(match.id, _delivery(inn1.id, pa[0].id, pa[1].id, pb[0].id, runs_batter=1))
    # 30 legal balls in innings 2 (overs 1..5), then 1 delivery + 1 penalty in over 6
    for _ in range(30):
        svc.submit_delivery(match.id, _delivery(inn2.id, pb[0].id, pb[1].id, pa[0].id, runs_batter=1))
    d6 = svc.submit_delivery(match.id, _delivery(inn2.id, pb[0].id, pb[1].id, pa[0].id, runs_batter=4))
    p6 = svc.submit_penalty(
        match.id,
        PenaltyInput(innings_id=inn2.id, scoring_team_id=team_b.id, penalty_runs=5),
    )
    assert d6.ball.over_number == 6
    assert p6.ball.over_number == 6

    queries = []

    def _count_queries(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    event.listen(b2_engine, "before_cursor_execute", _count_queries)
    try:
        resp = await client.get(f"/api/matches/{match.external_code}/balls?since=0")
    finally:
        event.remove(b2_engine, "before_cursor_execute", _count_queries)

    assert resp.status_code == 200
    events = resp.json()["balls"]
    assert len(events) == 33
    assert events[0]["event"] == "delivery"
    assert events[0]["delivery"]["innings"] == 1
    assert events[0]["delivery"]["over"] == 1

    delivery_over_6 = events[-2]
    assert delivery_over_6["event"] == "delivery"
    assert delivery_over_6["delivery"]["innings"] == 2
    assert delivery_over_6["delivery"]["over"] == 6

    penalty_over_6 = events[-1]
    assert penalty_over_6["event"] == "penalty"
    assert penalty_over_6["penalty"]["innings"] == 2
    assert penalty_over_6["penalty"]["over"] == 6
    assert penalty_over_6["penalty"]["penalty_runs"] == 5

    # 1 query for _resolve_match + 1 for _require_match + 1 joined query for balls+innings_no (no N+1)
    assert len(queries) == 3
    assert sum(1 for q in queries if "balls" in q) == 1
    assert not any(q.strip().startswith("SELECT innings.") for q in queries)


# ================================================================ audit: batter dismissal aggregation
def test_batter_dismissal_striker_non_striker_retired_hurt_and_retired_out(b2_session):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 6)
    pb = _make_players(b2_session, team_b, 2)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings_id = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings.id
    svc = build_scoring_service(b2_session)

    # 1. Striker pa[0] dismissed (bowled)
    svc.submit_delivery(
        match.id,
        _delivery(innings_id, pa[0].id, pa[1].id, pb[0].id, wicket_type="bowled", player_out_id=pa[0].id),
    )

    # 2. Non-striker run out:
    #    - pa[1] faced 0 balls (diamond duck at non-striker's end) while pa[2] is striker
    #    - pa[3] faced 1 ball earlier, then is run out at non-striker's end while pa[2] is striker
    svc.submit_delivery(
        match.id,
        _delivery(
            innings_id,
            pa[2].id,
            pa[1].id,
            pb[0].id,
            runs_batter=1,
            wicket_type="run_out",
            player_out_id=pa[1].id,
            fielder_id=pb[1].id,
        ),
    )
    svc.submit_delivery(match.id, _delivery(innings_id, pa[3].id, pa[2].id, pb[0].id, runs_batter=2))
    svc.submit_delivery(
        match.id,
        _delivery(
            innings_id,
            pa[2].id,
            pa[3].id,
            pb[0].id,
            wicket_type="run_out",
            player_out_id=pa[3].id,
            fielder_id=pb[1].id,
        ),
    )

    # 3. Retired hurt: pa[4] retires hurt (must NOT count as wicket or mark batter out)
    svc.submit_delivery(
        match.id,
        _delivery(innings_id, pa[4].id, pa[2].id, pb[0].id, wicket_type="retired_hurt", player_out_id=pa[4].id),
    )

    # 4. Retired out: pa[5] retires out (MUST count as wicket and mark batter out)
    svc.submit_delivery(
        match.id,
        _delivery(innings_id, pa[5].id, pa[2].id, pb[0].id, wicket_type="retired_out", player_out_id=pa[5].id),
    )

    sb = svc.get_scoreboard(match.id, match.external_code)
    inn = sb.innings[0]
    by_player = {b.player_id: b for b in inn.batters}

    # Total wickets: pa[0] bowled + pa[1] run out + pa[3] run out + pa[5] retired_out = 4 (excludes retired_hurt)
    assert inn.wickets == 4

    assert by_player[pa[0].id].is_out is True
    assert by_player[pa[1].id].is_out is True
    assert by_player[pa[1].id].balls_faced == 0
    assert by_player[pa[2].id].is_out is False  # striker on both run-outs must remain NOT out
    assert by_player[pa[3].id].is_out is True
    assert by_player[pa[3].id].runs == 2
    assert by_player[pa[4].id].is_out is False  # retired hurt is NOT out
    assert by_player[pa[5].id].is_out is True   # retired out IS out


# ================================================================ audit: standalone penalties & scoreboard
async def test_standalone_penalty_batting_and_fielding_attribution(client, b2_session):
    team_a, team_b = _make_teams(b2_session)
    team_c = build_team_service(b2_session).create_team(
        name=f"TC {uuid.uuid4().hex[:8]}", short_name=f"CC{uuid.uuid4().hex[:6]}"
    )
    pa = _make_players(b2_session, team_a, 2)
    pb = _make_players(b2_session, team_b, 1)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings
    svc = build_scoring_service(b2_session)

    d1 = svc.submit_delivery(match.id, _delivery(innings.id, pa[0].id, pa[1].id, pb[0].id, runs_batter=2))
    # Batting-side penalty (team_a is batting)
    p_bat = svc.submit_penalty(
        match.id,
        PenaltyInput(innings_id=innings.id, scoring_team_id=team_a.id, penalty_runs=5),
    )
    # Fielding-side penalty (team_b is bowling/fielding)
    p_fld = svc.submit_penalty(
        match.id,
        PenaltyInput(innings_id=innings.id, scoring_team_id=team_b.id, penalty_runs=5),
    )

    # Verify DB fields on standalone penalty events
    for p in (p_bat.ball, p_fld.ball):
        assert p.is_delivery is False
        assert p.batter_id is None
        assert p.non_striker_id is None
        assert p.bowler_id is None
        assert p.player_out_id is None
        assert p.fielder_id is None
        assert p.delivery_number_in_over is None
        assert p.is_legal is False
        assert p.batter_faced is False
        assert p.extras_penalty == 5
        assert p.over_number == 1

    assert p_bat.ball.sequence_no == d1.ball.sequence_no + 1
    assert p_fld.ball.sequence_no == d1.ball.sequence_no + 2

    # Scoreboard: only batting-side penalty counts toward innings runs and batting extras.penalties
    sb = svc.get_scoreboard(match.id, match.external_code)
    inn_sb = sb.innings[0]
    assert inn_sb.legal_balls == 1
    assert inn_sb.overs == "0.1"
    assert inn_sb.runs == 2 + 5  # delivery (2) + batting-side penalty (5); fielding-side (5) excluded
    assert inn_sb.extras.penalties == 5  # batting-side only
    assert inn_sb.batters[0].runs == 2 and inn_sb.batters[0].balls_faced == 1
    assert inn_sb.bowlers[0].balls == 1 and inn_sb.bowlers[0].runs_conceded == 2

    # Repository aggregate tracks fielding-side credit separately
    agg = BallRepository(b2_session).innings_aggregate(innings.id)
    assert agg["fielding_side_penalties"] == 5

    # Validation checks
    with pytest.raises(ValueError, match="participate"):
        svc.submit_penalty(
            match.id,
            PenaltyInput(innings_id=innings.id, scoring_team_id=team_c.id, penalty_runs=5),
        )
    with pytest.raises(ValueError, match="positive"):
        svc.submit_penalty(
            match.id,
            PenaltyInput(innings_id=innings.id, scoring_team_id=team_a.id, penalty_runs=0),
        )

    # Ball-history API preserves ordering and event types
    resp = await client.get(f"/api/matches/{match.external_code}/balls?since=0")
    assert resp.status_code == 200
    events = resp.json()["balls"]
    assert [e["event"] for e in events] == ["delivery", "penalty", "penalty"]
    assert events[1]["penalty"]["scoring_team_id"] == team_a.id
    assert events[2]["penalty"]["scoring_team_id"] == team_b.id


def test_penalty_sequence_rollback_on_insert_failure(b2_session, monkeypatch):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 2)
    pb = _make_players(b2_session, team_b, 1)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    innings = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings
    svc = build_scoring_service(b2_session)

    d1 = svc.submit_delivery(match.id, _delivery(innings.id, pa[0].id, pa[1].id, pb[0].id, runs_batter=1))
    seq_before = d1.ball.sequence_no

    def _boom(**kwargs):
        raise RuntimeError("simulated insert failure")

    monkeypatch.setattr(svc._balls, "create", _boom)
    with pytest.raises(RuntimeError, match="simulated insert failure"):
        svc.submit_penalty(
            match.id,
            PenaltyInput(innings_id=innings.id, scoring_team_id=team_a.id, penalty_runs=5),
        )
    monkeypatch.undo()

    b2_session.refresh(match)
    assert match.ball_sequence_counter == seq_before

    p_ok = svc.submit_penalty(
        match.id,
        PenaltyInput(innings_id=innings.id, scoring_team_id=team_a.id, penalty_runs=5),
    )
    assert p_ok.ball.sequence_no == seq_before + 1


# ================================================================ audit: duplicate simulator protection
def test_simulator_advisory_lock_prevents_duplicate_workers(b2_engine, monkeypatch):
    c1 = b2_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    c2 = b2_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    c3 = b2_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    try:
        # First worker acquires lock for "demo"
        assert acquire_simulator_lock(c1, "demo") is True
        # Second worker targeting the same match is blocked
        assert acquire_simulator_lock(c2, "demo") is False
        # Different target match uses an independent lock key
        assert acquire_simulator_lock(c2, "other-match") is True
        release_simulator_lock(c2, "other-match")

        # Graceful release allows another worker to acquire
        release_simulator_lock(c1, "demo")
        assert acquire_simulator_lock(c2, "demo") is True

        # Simulated DB connection failure (invalidate + close without unlock)
        # must not leave the system permanently locked
        c2.invalidate()
        c2.close()
        assert acquire_simulator_lock(c3, "demo") is True

        # While c3 holds the lock, run_demo_simulator exits immediately without writing
        from app.models import Ball
        from sqlalchemy import func, select

        with b2_engine.connect() as verify_conn:
            balls_before = verify_conn.execute(select(func.count()).select_from(Ball)).scalar_one()
        monkeypatch.setattr(
            "app.services.simulator._open_lock_connection",
            lambda: b2_engine.connect().execution_options(isolation_level="AUTOCOMMIT"),
        )
        run_demo_simulator("demo")  # must exit immediately on lock contention
        with b2_engine.connect() as verify_conn:
            balls_after = verify_conn.execute(select(func.count()).select_from(Ball)).scalar_one()
        assert balls_after == balls_before
    finally:
        release_simulator_lock(c1, "demo")
        release_simulator_lock(c3, "demo")
        c1.close()
        c3.close()


def test_scoreboard_fetches_only_participating_players_not_global_500(b2_session, monkeypatch):
    team_a, team_b = _make_teams(b2_session)
    pa = _make_players(b2_session, team_a, 2)
    pb = _make_players(b2_session, team_b, 2)
    match = _make_match(b2_session, team_a, team_b)
    _add_squad(b2_session, match.id, team_a, pa)
    _add_squad(b2_session, match.id, team_b, pb)
    inn1 = _add_innings(b2_session, match.id, team_a.id, team_b.id).innings

    svc = build_scoring_service(b2_session)
    svc.submit_delivery(match.id, _delivery(inn1.id, pa[0].id, pa[1].id, pb[0].id, runs_batter=4))

    called = {"list_players": 0, "get_by_ids": []}
    orig_get_by_ids = svc._players.get_by_ids

    def _spy_list_players(*args, **kwargs):
        called["list_players"] += 1
        return []

    def _spy_get_by_ids(ids):
        called["get_by_ids"].append(sorted(ids))
        return orig_get_by_ids(ids)

    monkeypatch.setattr(svc._players, "list_players", _spy_list_players)
    monkeypatch.setattr(svc._players, "get_by_ids", _spy_get_by_ids)

    sb = svc.get_scoreboard(match.id, match.external_code)
    assert called["list_players"] == 0
    assert called["get_by_ids"] == [sorted([pa[0].id, pb[0].id])]
    assert sb.innings[0].batters[0].name == pa[0].name
    assert sb.innings[0].bowlers[0].name == pb[0].name


def test_simulator_bounded_run_releases_lock_cleanly(b2_engine, monkeypatch):
    """Run simulator for 2 bounded deliveries and confirm advisory lock is released cleanly."""
    from sqlalchemy.orm import sessionmaker

    SimSession = sessionmaker(bind=b2_engine, expire_on_commit=False)
    seed_db = SimSession()
    try:
        team_a, team_b = _make_teams(seed_db)
        pa = _make_players(seed_db, team_a, 3)
        pb = _make_players(seed_db, team_b, 3)
        match = _make_match(seed_db, team_a, team_b)
        sim_code = match.external_code
        _add_squad(seed_db, match.id, team_a, pa)
        _add_squad(seed_db, match.id, team_b, pb)
        _add_innings(seed_db, match.id, team_a.id, team_b.id)
    finally:
        seed_db.close()

    from app.services.scoring_service import build_scoring_service

    monkeypatch.setattr(
        "app.services.simulator._open_lock_connection",
        lambda: b2_engine.connect().execution_options(isolation_level="AUTOCOMMIT"),
    )

    def _build_test_sim_session():
        s = SimSession()
        return s, build_scoring_service(
            s,
            publisher=lambda *_: True,
            commentary_enqueuer=lambda *_: True,
            summary_enqueuer=lambda *_: True,
        )

    monkeypatch.setattr("app.services.simulator._build_service_in_session", _build_test_sim_session)

    generated = run_demo_simulator(target_code=sim_code, max_deliveries=2, interval_seconds=0.0)
    assert generated == 2

    # Confirm advisory lock was released so a follow-up worker can acquire immediately
    check_conn = b2_engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    try:
        assert acquire_simulator_lock(check_conn, sim_code) is True
        release_simulator_lock(check_conn, sim_code)
    finally:
        check_conn.close()
