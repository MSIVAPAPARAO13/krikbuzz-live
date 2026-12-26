"""HTTP tests for admin match management endpoints (Phase 4 Step 6).

Isolation: a disposable ``krikbuzz_admin_matches_test`` PostgreSQL database is
created, migrated to head and dropped per session; the fixture asserts the
bound database is not the development database and overrides the match/auth/
team/user service providers onto a session over that engine. JWT signing uses
a freshly generated test secret applied through monkeypatched settings; no
real credential is used or printed.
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

from app.api.deps import (
    get_auth_service,
    get_match_service,
    get_player_service,
    get_team_service,
    get_user_repository,
)
from app.core.config import get_settings
from app.core.jwt import create_access_token
from app.main import app
from app.models import Match, User
from app.repositories import UserRepository
from app.services.auth_service import build_auth_service
from app.services.match_service import build_match_service
from app.services.player_service import build_player_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_admin_matches_test"
CREATE_URL = "/api/admin/matches"
TEST_SECRET = secrets.token_urlsafe(48)


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def admin_matches_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(
            f"Local PostgreSQL unavailable; admin match tests skipped. ({exc.orig})"
        )
        raise

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = _url_string(
        _url_for(TEST_DB_NAME)
    )
    engine = create_engine(_url_string(_url_for(TEST_DB_NAME)))
    assert engine.url.database == TEST_DB_NAME
    assert engine.url.database != make_url(
        get_settings().effective_database_url()
    ).database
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
def session(admin_matches_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "jwt_access_token_expire_minutes", 30)

    factory = sessionmaker(bind=admin_matches_engine, expire_on_commit=False)
    db = factory()
    app.dependency_overrides[get_match_service] = lambda: build_match_service(db)
    app.dependency_overrides[get_team_service] = lambda: build_team_service(db)
    app.dependency_overrides[get_player_service] = lambda: build_player_service(db)
    app.dependency_overrides[get_auth_service] = lambda: build_auth_service(db)
    app.dependency_overrides[get_user_repository] = lambda: UserRepository(db)
    yield db
    app.dependency_overrides.pop(get_match_service, None)
    app.dependency_overrides.pop(get_team_service, None)
    app.dependency_overrides.pop(get_player_service, None)
    app.dependency_overrides.pop(get_auth_service, None)
    app.dependency_overrides.pop(get_user_repository, None)
    db.rollback()
    db.close()


@pytest.fixture()
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


def _email() -> str:
    return f"admin-{uuid.uuid4().hex[:10]}@example.com"


def _make_teams(db):
    tag = uuid.uuid4().hex[:10]
    team_service = build_team_service(db)
    return (
        team_service.create_team(
            name=f"Alpha {tag}", short_name=f"AL{tag[:6]}"
        ),
        team_service.create_team(
            name=f"Beta {tag}", short_name=f"BE{tag[:6]}"
        ),
    )


def _admin_headers(db) -> dict:
    result = build_auth_service(db).signup(
        _email(), "password123", "Match Admin"
    )
    user = UserRepository(db).get_by_id(result.id)
    user.role = "admin"
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def _fan_headers(db) -> dict:
    result = build_auth_service(db).signup(
        _email(), "password123", "Cricket Fan"
    )
    return {"Authorization": f"Bearer {create_access_token(result.id)}"}


def _create_body(team_a_id: int, team_b_id: int, **overrides) -> dict:
    body = {
        "external_code": f"adm-{uuid.uuid4().hex[:10]}",
        "format": "T20",
        "status": "scheduled",
        "team_a_id": team_a_id,
        "team_b_id": team_b_id,
        "overs_limit": 20,
        "venue": "Wankhede Stadium",
        "start_at": None,
    }
    body.update(overrides)
    return body


async def _seed_match(db, team_a, team_b, **overrides):
    body = _create_body(team_a.id, team_b.id, **overrides)
    response = await _post_create(None, db, body)
    assert response.status_code == 201
    return response.json(), body


async def _post_create(headers, db, body):
    transport_client = AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    )
    async with transport_client as client:
        return await client.post(
            CREATE_URL, json=body, headers=headers or _admin_headers(db)
        )


# ---------------------------------------------------------------- authorization
async def test_authorization_matrix_for_admin_match_endpoints(client, session):
    team_a, team_b = _make_teams(session)
    body = _create_body(team_a.id, team_b.id)
    invalid_token = {"Authorization": "Bearer not.a.jwt"}

    unauthenticated = await client.post(CREATE_URL, json=body)
    invalid = await client.post(CREATE_URL, json=body, headers=invalid_token)
    fan_create = await client.post(
        CREATE_URL, json=body, headers=_fan_headers(session)
    )
    assert unauthenticated.status_code == 401
    assert invalid.status_code == 401
    assert fan_create.status_code == 403

    fan = _fan_headers(session)
    admin = _admin_headers(session)
    created, created_body = await _seed_match(session, team_a, team_b)
    match_id = created["id"]

    missing_get = await client.get(f"{CREATE_URL}/999999")
    fan_get = await client.get(f"{CREATE_URL}/{match_id}", headers=fan)
    missing_patch = await client.patch(
        f"{CREATE_URL}/999999", json={"venue": "X"}, headers=admin
    )
    fan_patch = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"venue": "X"}, headers=fan
    )
    assert missing_get.status_code == 401
    assert fan_get.status_code == 403
    assert fan_patch.status_code == 403
    assert missing_patch.status_code == 404


# --------------------------------------------------------------------- creation
async def test_admin_create_match_success_and_validation_failures(client, session):
    team_a, team_b = _make_teams(session)
    team_c = build_team_service(session).create_team(
        name=f"Gamma {uuid.uuid4().hex[:8]}",
        short_name=f"GA{uuid.uuid4().hex[:6]}",
    )
    admin = _admin_headers(session)

    valid = await client.post(
        CREATE_URL, json=_create_body(team_a.id, team_b.id), headers=admin
    )
    assert valid.status_code == 201
    payload = valid.json()
    assert payload["id"] == payload["id"].strip()
    assert payload["format"] == "T20" and payload["status"] == "scheduled"
    assert payload["venue"] == "Wankhede Stadium"
    assert payload["overs_limit"] == 20
    assert payload["team_a"]["id"] == team_a.id
    assert payload["team_b"]["id"] == team_b.id
    assert set(payload) == {
        "id",
        "format",
        "status",
        "team_a",
        "team_b",
        "venue",
        "start_at",
        "overs_limit",
        "toss_winner",
        "toss_decision",
        "winner",
        "result_summary",
    }
    assert "password_hash" not in valid.text

    same_team = await client.post(
        CREATE_URL,
        json=_create_body(team_a.id, team_a.id),
        headers=admin,
    )
    assert same_team.status_code == 422

    missing_a = await client.post(
        CREATE_URL,
        json=_create_body(10**9, team_b.id),
        headers=admin,
    )
    missing_b = await client.post(
        CREATE_URL,
        json=_create_body(team_a.id, 10**9),
        headers=admin,
    )
    assert missing_a.status_code == missing_b.status_code == 404

    duplicate = await client.post(
        CREATE_URL,
        json=_create_body(team_a.id, team_b.id, external_code=payload["id"]),
        headers=admin,
    )
    assert duplicate.status_code == 409
    assert duplicate.json() == {
        "detail": "a match with this external code already exists"
    }

    invalid_status = await client.post(
        CREATE_URL,
        json=_create_body(team_a.id, team_b.id, status="paused"),
        headers=admin,
    )
    invalid_format = await client.post(
        CREATE_URL,
        json=_create_body(team_a.id, team_b.id, format="FIVE5"),
        headers=admin,
    )
    invalid_overs = await client.post(
        CREATE_URL,
        json=_create_body(team_a.id, team_b.id, overs_limit=0),
        headers=admin,
    )
    for response in (invalid_status, invalid_format, invalid_overs):
        assert response.status_code == 422

    for forbidden_extra in (
        {"role": "admin"},
        {"ball_sequence_counter": 99},
        {"deleted_at": "2026-01-01T00:00:00Z"},
        {"team_a_id": team_c.id, "team_b_id": team_b.id, "extra": True},
    ):
        body = _create_body(team_a.id, team_b.id)
        body.update(forbidden_extra)
        rejected = await client.post(CREATE_URL, json=body, headers=admin)
        assert rejected.status_code == 422

    missing_field = dict(_create_body(team_a.id, team_b.id))
    missing_field.pop("team_b_id")
    incomplete = await client.post(CREATE_URL, json=missing_field, headers=admin)
    assert incomplete.status_code == 422


# ------------------------------------------------------------------- retrieval
async def test_admin_get_match_details_and_soft_delete_policy(client, session):
    team_a, team_b = _make_teams(session)
    admin = _admin_headers(session)
    created, _ = await _seed_match(session, team_a, team_b)
    # The path uses the internal match id; resolve it from the disposable DB.
    match = (
        session.query(Match)
        .filter(Match.external_code == created["id"])
        .one()
    )

    found = await client.get(f"{CREATE_URL}/{match.id}", headers=admin)
    assert found.status_code == 200
    assert found.json()["id"] == created["id"]
    assert found.json()["team_b"]["short_name"] == team_b.short_name
    assert found.json()["toss_winner"] is None
    assert found.json()["winner"] is None
    assert "deleted_at" not in found.text
    assert "ball_sequence_counter" not in found.text

    missing = await client.get(f"{CREATE_URL}/999999", headers=admin)
    assert missing.status_code == 404
    assert missing.json() == {"detail": "match not found"}

    match.deleted_at = text("now()")
    session.commit()
    soft_deleted = await client.get(f"{CREATE_URL}/{match.id}", headers=admin)
    assert soft_deleted.status_code == 404


# ----------------------------------------------------------------------- update
async def test_admin_patch_update_semantics_and_forbidden_fields(client, session):
    team_a, team_b = _make_teams(session)
    team_c = build_team_service(session).create_team(
        name=f"Delta {uuid.uuid4().hex[:8]}",
        short_name=f"DE{uuid.uuid4().hex[:6]}",
    )
    admin = _admin_headers(session)
    created, _ = await _seed_match(session, team_a, team_b)
    match = (
        session.query(Match)
        .filter(Match.external_code == created["id"])
        .one()
    )
    match_id = match.id

    updated = await client.patch(
        f"{CREATE_URL}/{match_id}",
        json={
            "status": "live",
            "venue": "M. Chinnaswamy Stadium",
            "toss_winner_id": team_b.id,
            "toss_decision": "bowl",
            "winner_id": team_b.id,
            "result_summary": "Beta won by 5 wickets",
        },
        headers=admin,
    )
    assert updated.status_code == 200
    updated_body = updated.json()
    assert updated_body["status"] == "live"
    assert updated_body["venue"] == "M. Chinnaswamy Stadium"
    assert updated_body["toss_winner"]["id"] == team_b.id
    assert updated_body["toss_decision"] == "bowl"
    assert updated_body["winner"]["id"] == team_b.id
    assert updated_body["result_summary"] == "Beta won by 5 wickets"
    assert updated_body["format"] == "T20"  # unchanged
    assert updated_body["overs_limit"] == 20  # unchanged
    assert updated_body["team_a"]["id"] == team_a.id  # immutable participation
    assert updated_body["team_b"]["id"] == team_b.id

    partial = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"overs_limit": 10}, headers=admin
    )
    assert partial.status_code == 200
    partial_body = partial.json()
    assert partial_body["overs_limit"] == 10
    assert partial_body["venue"] == "M. Chinnaswamy Stadium"
    assert partial_body["status"] == "live"

    cleared = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"venue": None}, headers=admin
    )
    assert cleared.status_code == 200
    assert cleared.json()["venue"] is None

    invalid_toss = await client.patch(
        f"{CREATE_URL}/{match_id}",
        json={"toss_winner_id": team_c.id},
        headers=admin,
    )
    invalid_winner = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"winner_id": team_c.id}, headers=admin
    )
    invalid_decision = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"toss_decision": "spin"}, headers=admin
    )
    invalid_format = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"format": "FIVE5"}, headers=admin
    )
    invalid_status = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"status": "paused"}, headers=admin
    )
    invalid_overs = await client.patch(
        f"{CREATE_URL}/{match_id}", json={"overs_limit": 0}, headers=admin
    )
    for response in (
        invalid_toss,
        invalid_winner,
        invalid_decision,
        invalid_format,
        invalid_status,
        invalid_overs,
    ):
        assert response.status_code == 422

    for forbidden_payload in (
        {"team_a_id": team_c.id},
        {"team_b_id": team_c.id},
        {"external_code": "new-code"},
        {"ball_sequence_counter": 42},
        {"deleted_at": "2026-01-01T00:00:00Z"},
        {"id": 999},
        {"created_at": "2026-01-01T00:00:00Z"},
    ):
        rejected = await client.patch(
            f"{CREATE_URL}/{match_id}", json=forbidden_payload, headers=admin
        )
        assert rejected.status_code == 422

    missing = await client.patch(
        f"{CREATE_URL}/999999", json={"venue": "X"}, headers=admin
    )
    assert missing.status_code == 404


# ------------------------------------------------------------------ regression
async def test_public_listing_and_health_remain_unaffected(client, session):
    team_a, team_b = _make_teams(session)
    created, _ = await _seed_match(session, team_a, team_b)

    listing = await client.get("/api/matches")
    assert listing.status_code == 200
    assert created["id"] in {m["id"] for m in listing.json()["matches"]}

    health = await client.get("/api/health")
    assert health.status_code == 200 and health.json() == {"status": "ok"}

    signup = await client.post(
        "/api/auth/signup",
        json={
            "email": _email(),
            "password": "password123",
            "name": "Cricket Fan",
        },
    )
    assert signup.status_code == 201 and "token" in signup.json()


async def test_admin_list_matches_and_team_player_endpoints(client, session):
    admin = _admin_headers(session)
    fan = _fan_headers(session)

    # RBAC: fan -> 403, unauthenticated -> 401
    for path in ("/api/admin/matches", "/api/admin/teams", "/api/admin/players"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=fan)).status_code == 403

    assert (
        await client.post(
            "/api/admin/teams",
            json={"name": "Unauthorized XI", "short_name": "UXI"},
            headers=fan,
        )
    ).status_code == 403

    # Create two teams via admin API
    tag = uuid.uuid4().hex[:6]
    t1 = await client.post(
        "/api/admin/teams",
        json={"name": f"Titans {tag}", "short_name": f"T{tag[:4].upper()}"},
        headers=admin,
    )
    assert t1.status_code == 201
    team1 = t1.json()

    t2 = await client.post(
        "/api/admin/teams",
        json={"name": f"Strikers {tag}", "short_name": f"S{tag[:4].upper()}"},
        headers=admin,
    )
    assert t2.status_code == 201
    team2 = t2.json()

    dup_team = await client.post(
        "/api/admin/teams",
        json={"name": team1["name"], "short_name": "ZZZ99"},
        headers=admin,
    )
    assert dup_team.status_code == 409

    listed_teams = await client.get("/api/admin/teams", headers=admin)
    assert listed_teams.status_code == 200
    assert {t["id"] for t in listed_teams.json()["teams"]}.issuperset(
        {team1["id"], team2["id"]}
    )

    # Create players for team1
    p1 = await client.post(
        "/api/admin/players",
        json={"team_id": team1["id"], "name": f"Player One {tag}", "role": "batter"},
        headers=admin,
    )
    assert p1.status_code == 201
    assert (
        await client.post(
            "/api/admin/players",
            json={"team_id": team1["id"], "name": f"Player One {tag}"},
            headers=admin,
        )
    ).status_code == 409

    listed_players = await client.get(
        f"/api/admin/players?team_id={team1['id']}", headers=admin
    )
    assert listed_players.status_code == 200
    assert [p["id"] for p in listed_players.json()["players"]] == [p1.json()["id"]]

    # Create match using the new teams and verify GET /api/admin/matches exposes integer match_id
    code = f"adm-{tag}"
    created = await client.post(
        CREATE_URL,
        json={
            "external_code": code,
            "format": "T20",
            "status": "scheduled",
            "team_a_id": team1["id"],
            "team_b_id": team2["id"],
            "overs_limit": 20,
        },
        headers=admin,
    )
    assert created.status_code == 201

    admin_list = await client.get(CREATE_URL, headers=admin)
    assert admin_list.status_code == 200
    row = next((m for m in admin_list.json()["matches"] if m["id"] == code), None)
    assert row is not None and isinstance(row["match_id"], int) and row["match_id"] >= 1
