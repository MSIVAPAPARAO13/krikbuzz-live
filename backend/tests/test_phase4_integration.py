"""Phase 4 batch integration tests: squads, innings, demo seed, regression.

Disposable database ``krikbuzz_p4_integration_test`` — created, migrated and
dropped per session. The development database is never touched.
"""

import os
import secrets
import uuid

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_auth_service, get_innings_service, get_match_service, get_squad_service, get_user_repository
from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.main import app
from app.models import User
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service
from app.services.demo_match_service import seed_demo_match
from app.services.innings_service import build_innings_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.squad_service import build_squad_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_p4_integration_test"
TEST_SECRET = secrets.token_urlsafe(48)


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def p4_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"PostgreSQL unavailable; p4 integration tests skipped. ({exc.orig})")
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


@pytest.fixture()
def p4_session(p4_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)
    factory = sessionmaker(bind=p4_engine, expire_on_commit=False)
    db = factory()
    app.dependency_overrides[get_match_service] = lambda: build_match_service(db)
    app.dependency_overrides[get_squad_service] = lambda: build_squad_service(db)
    app.dependency_overrides[get_innings_service] = lambda: build_innings_service(db)
    app.dependency_overrides[get_auth_service] = lambda: build_auth_service(db)
    app.dependency_overrides[get_user_repository] = lambda: UserRepository(db)
    yield db
    app.dependency_overrides.pop(get_match_service, None)
    app.dependency_overrides.pop(get_squad_service, None)
    app.dependency_overrides.pop(get_innings_service, None)
    app.dependency_overrides.pop(get_auth_service, None)
    app.dependency_overrides.pop(get_user_repository, None)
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
    return svc.create_team(name=f"TeamA {tag}", short_name=f"AA{tag[:6]}"), \
           svc.create_team(name=f"TeamB {tag}", short_name=f"BB{tag[:6]}")


def _make_players(db, team, count=2):
    svc = build_player_service(db)
    return [svc.create_player(team_id=team.id, name=f"P{uuid.uuid4().hex[:8]}") for _ in range(count)]


def _admin_headers(db):
    result = build_auth_service(db).signup(_email(), "password123", "Admin")
    user = UserRepository(db).get_by_id(result.id)
    user.role = "admin"
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def _fan_headers(db):
    result = build_auth_service(db).signup(_email(), "password123", "Fan")
    return {"Authorization": f"Bearer {create_access_token(result.id)}"}


async def _create_match(db, team_a, team_b):
    svc = build_match_service(db)
    return svc.create_match(
        external_code=f"p4-{uuid.uuid4().hex[:10]}",
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )


# ====================================================================== squads
async def test_squad_lifecycle_via_http(client, p4_session):
    team_a, team_b = _make_teams(p4_session)
    players_a = _make_players(p4_session, team_a, 2)
    players_b = _make_players(p4_session, team_b, 1)
    match = await _create_match(p4_session, team_a, team_b)
    admin = _admin_headers(p4_session)
    fan = _fan_headers(p4_session)

    # Fan and unauthenticated access denied.
    for headers in (None, fan):
        resp = await client.post(f"/api/admin/matches/{match.id}/squads",
                                 json={"player_id": players_a[0].id}, headers=headers)
        assert resp.status_code in (401, 403)

    # Successful add.
    resp = await client.post(f"/api/admin/matches/{match.id}/squads",
                             json={"player_id": players_a[0].id, "is_captain": True}, headers=admin)
    assert resp.status_code == 201
    body = resp.json()
    assert body["player"]["id"] == players_a[0].id and body["is_captain"] is True

    # Duplicate player rejected (409).
    dup = await client.post(f"/api/admin/matches/{match.id}/squads",
                            json={"player_id": players_a[0].id}, headers=admin)
    assert dup.status_code == 409

    # Player from non-participating team rejected.
    team_c = build_team_service(p4_session).create_team(
        name=f"C {uuid.uuid4().hex[:8]}", short_name=f"CC{uuid.uuid4().hex[:6]}")
    outsider = build_player_service(p4_session).create_player(
        team_id=team_c.id, name=f"X{uuid.uuid4().hex[:8]}")
    invalid = await client.post(f"/api/admin/matches/{match.id}/squads",
                                json={"player_id": outsider.id}, headers=admin)
    assert invalid.status_code == 422

    # Second captain for same team rejected.
    second_cap = await client.post(f"/api/admin/matches/{match.id}/squads",
                                   json={"player_id": players_a[1].id, "is_captain": True}, headers=admin)
    assert second_cap.status_code == 422

    # Valid second player added.
    ok = await client.post(f"/api/admin/matches/{match.id}/squads",
                           json={"player_id": players_a[1].id}, headers=admin)
    assert ok.status_code == 201

    # Retrieve full squad.
    squad_resp = await client.get(f"/api/admin/matches/{match.id}/squads", headers=admin)
    assert squad_resp.status_code == 200
    pids = {m["player"]["id"] for m in squad_resp.json()["squad"]}
    assert {players_a[0].id, players_a[1].id} == pids

    # Retrieve single member.
    member_resp = await client.get(f"/api/admin/matches/{match.id}/squads/{players_a[0].id}", headers=admin)
    assert member_resp.status_code == 200
    assert member_resp.json()["is_captain"] is True

    # Patch: transfer captaincy.
    patch_resp = await client.patch(
        f"/api/admin/matches/{match.id}/squads/{players_a[0].id}",
        json={"is_captain": False}, headers=admin)
    assert patch_resp.status_code == 200
    assert patch_resp.json()["is_captain"] is False

    # Patch invalid role rejected.
    bad_role = await client.patch(
        f"/api/admin/matches/{match.id}/squads/{players_a[0].id}",
        json={"role_in_match": "superstar"}, headers=admin)
    assert bad_role.status_code == 422


# ==================================================================== innings
async def test_innings_lifecycle_via_http(client, p4_session):
    team_a, team_b = _make_teams(p4_session)
    match = await _create_match(p4_session, team_a, team_b)
    admin = _admin_headers(p4_session)
    fan = _fan_headers(p4_session)
    create_url = f"/api/admin/matches/{match.id}/innings"
    list_url = f"/api/matches/{match.id}/innings"

    # Fan/unauthenticated creation denied.
    for headers in (None, fan):
        resp = await client.post(create_url, json={"batting_team_id": team_a.id}, headers=headers)
        assert resp.status_code in (401, 403)

    # First innings.
    resp1 = await client.post(create_url, json={"batting_team_id": team_a.id, "bowling_team_id": team_b.id}, headers=admin)
    assert resp1.status_code == 201
    body1 = resp1.json()
    assert body1["innings"] == 1 and body1["batting_team"]["id"] == team_a.id

    # Second innings (auto bowling team).
    resp2 = await client.post(create_url, json={"batting_team_id": team_b.id}, headers=admin)
    assert resp2.status_code == 201 and resp2.json()["innings"] == 2

    # Same batting/bowling team rejected.
    same = await client.post(create_url, json={"batting_team_id": team_a.id, "bowling_team_id": team_a.id}, headers=admin)
    assert same.status_code == 422

    # Non-participant team rejected.
    team_c = build_team_service(p4_session).create_team(
        name=f"D {uuid.uuid4().hex[:8]}", short_name=f"DD{uuid.uuid4().hex[:6]}")
    outsider_innings = await client.post(create_url, json={"batting_team_id": team_c.id}, headers=admin)
    assert outsider_innings.status_code == 422

    # Public listing returns both, ordered by innings number.
    listing = await client.get(list_url)
    assert listing.status_code == 200
    numbers = [i["innings"] for i in listing.json()["innings"]]
    assert numbers == sorted(numbers) == [1, 2]

    # Public detail.
    innings1_id = build_innings_service(p4_session)._repository.list_by_match(match.id)[0].id
    detail = await client.get(f"{list_url}/{innings1_id}")
    assert detail.status_code == 200 and detail.json()["innings"] == 1

    # Missing innings.
    not_found = await client.get(f"{list_url}/99999")
    assert not_found.status_code == 404


# ==================================================================== demo seed
def test_demo_seed_idempotency(p4_session):
    report1 = seed_demo_match(p4_session, confirm=True)
    assert report1.match_created is True and not report1.dry_run
    assert report1.teams_created == 2
    assert report1.players_created == 22
    assert report1.squad_members_created == 22
    assert report1.innings_created == 2

    report2 = seed_demo_match(p4_session, confirm=True)
    assert report2.teams_created == report2.players_created == 0
    assert report2.match_created is False and report2.match_restored is False
    assert report2.squad_members_created == report2.innings_created == 0

    from app.repositories import MatchRepository
    match = MatchRepository(p4_session).get_by_external_code("demo")
    assert match is not None and match.deleted_at is None


def test_demo_dry_run_writes_nothing(p4_session):
    from app.repositories import MatchRepository
    before = MatchRepository(p4_session).get_by_external_code("demo", include_deleted=True)
    report = seed_demo_match(p4_session, dry_run=True)
    assert report.dry_run is True
    after = MatchRepository(p4_session).get_by_external_code("demo", include_deleted=True)
    assert before == after


def test_demo_soft_deleted_match_is_restored(p4_session):
    from app.repositories import MatchRepository
    mr = MatchRepository(p4_session)
    match = mr.get_by_external_code("demo")
    if match is None:
        seed_demo_match(p4_session, confirm=True)
        match = mr.get_by_external_code("demo")
    match.deleted_at = text("now()")
    p4_session.commit()
    assert mr.get_by_external_code("demo") is None
    report = seed_demo_match(p4_session, confirm=True)
    assert report.match_restored is True
    assert mr.get_by_external_code("demo") is not None


def test_demo_seed_requires_explicit_flag(p4_session):
    with pytest.raises(ValueError):
        seed_demo_match(p4_session)  # neither confirm nor dry_run


# ================================================================= regression
async def test_phase4_regression_public_listing_health_auth(client, p4_session):
    team_a, team_b = _make_teams(p4_session)
    svc = build_match_service(p4_session)
    svc.create_match(external_code=f"reg-{uuid.uuid4().hex[:10]}", match_format="T20",
                     team_a_id=team_a.id, team_b_id=team_b.id)
    listing = await client.get("/api/matches")
    assert listing.status_code == 200 and len(listing.json()["matches"]) >= 1
    health = await client.get("/api/health")
    assert health.status_code == 200 and health.json() == {"status": "ok"}
    signup = await client.post("/api/auth/signup",
                               json={"email": f"reg-{uuid.uuid4().hex[:10]}@example.com",
                                     "password": "password123", "name": "Fan"})
    assert signup.status_code == 201 and "token" in signup.json()
