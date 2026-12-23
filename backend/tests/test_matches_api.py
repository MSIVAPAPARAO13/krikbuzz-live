"""HTTP tests for GET /api/matches (Phase 4 Step 5).

Isolation: a disposable ``krikbuzz_matches_api_test`` PostgreSQL database is
created, migrated to head and dropped per session; the fixture asserts the
bound database is not the development database and overrides the match and
auth service providers onto a session over that engine, so no request touches
the application engine bound to the development DATABASE_URL. Seeded
teams/matches/participation rows live only in the disposable database.
"""

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_auth_service, get_match_service
from app.core.config import get_settings
from app.main import app
from app.services.auth_service import build_auth_service
from app.services.match_service import build_match_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_matches_api_test"
LIST_URL = "/api/matches"


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def matches_api_engine():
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
            f"Local PostgreSQL unavailable; matches API tests skipped. ({exc.orig})"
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
def session(matches_api_engine, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "jwt_secret_key", __import__("pydantic").SecretStr("x" * 48)
    )
    factory = sessionmaker(bind=matches_api_engine, expire_on_commit=False)
    db = factory()
    app.dependency_overrides[get_match_service] = lambda: build_match_service(db)
    app.dependency_overrides[get_auth_service] = lambda: build_auth_service(db)
    yield db
    app.dependency_overrides.pop(get_match_service, None)
    app.dependency_overrides.pop(get_auth_service, None)
    db.rollback()
    db.close()


@pytest.fixture()
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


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


async def test_empty_listing_returns_200_with_empty_collection(client, session):
    response = await client.get(LIST_URL)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"matches", "meta"}
    assert body["matches"] == []
    assert set(body["meta"]) == {"page", "page_size", "total"}
    assert body["meta"] == {"page": 1, "page_size": 20, "total": 0}


async def test_listing_returns_active_matches_with_public_ids_and_fields(
    client, session
):
    team_a, team_b = _make_teams(session)
    match_service = build_match_service(session)
    seeded = [
        match_service.create_match(
            external_code=f"api-{uuid.uuid4().hex[:8]}",
            match_format="T20",
            match_status=match_status,
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            venue="Wankhede Stadium",
            overs_limit=20,
        )
        for match_status in ("scheduled", "live", "completed")
    ]

    response = await client.get(LIST_URL)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"matches", "meta"}

    listed = {match["id"]: match for match in body["matches"]}
    for match in seeded:
        assert match.external_code in listed
        payload = listed[match.external_code]
        assert payload["id"] == match.external_code  # public id, not internal
        assert payload["format"] == "T20"
        assert payload["status"] == match.status
        assert payload["venue"] == "Wankhede Stadium"
        assert payload["overs_limit"] == 20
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
        assert set(payload["team_a"]) == {"id", "name", "short_name"}
        assert payload["team_a"]["id"] == team_a.id
        assert payload["team_b"]["id"] == team_b.id
        assert payload["team_a"]["short_name"] == team_a.short_name

    assert body["meta"]["total"] >= len(seeded)
    assert body["meta"]["page"] == 1 and body["meta"]["page_size"] == 20
    assert "password_hash" not in response.text
    assert "deleted_at" not in response.text
    assert "ball_sequence_counter" not in response.text


async def test_status_filter_limit_offset_and_total_semantics(client, session):
    team_a, team_b = _make_teams(session)
    match_service = build_match_service(session)
    live_codes = []
    scheduled_codes = []
    for match_status, bucket in (
        ("live", live_codes),
        ("live", live_codes),
        ("live", live_codes),
        ("scheduled", scheduled_codes),
    ):
        match = match_service.create_match(
            external_code=f"api-{uuid.uuid4().hex[:8]}",
            match_format="ODI",
            match_status=match_status,
            team_a_id=team_a.id,
            team_b_id=team_b.id,
        )
        bucket.append(match.external_code)

    live_response = await client.get(LIST_URL, params={"status": "live"})
    assert live_response.status_code == 200
    live_body = live_response.json()
    assert live_body["meta"]["total"] >= 3
    returned_live = {m["id"] for m in live_body["matches"]}
    assert set(live_codes) <= returned_live
    assert set(scheduled_codes).isdisjoint(returned_live)
    assert all(m["status"] == "live" for m in live_body["matches"])

    limited = await client.get(LIST_URL, params={"limit": 1})
    assert limited.status_code == 200
    limited_body = limited.json()
    assert len(limited_body["matches"]) == 1
    assert limited_body["meta"]["page_size"] == 1
    assert limited_body["meta"]["page"] == 1
    assert limited_body["meta"]["total"] >= live_body["meta"]["total"]

    paged = await client.get(LIST_URL, params={"limit": 1, "offset": 1})
    assert paged.status_code == 200
    paged_body = paged.json()
    assert len(paged_body["matches"]) == 1
    assert paged_body["meta"]["page"] == 2
    first_id = limited_body["matches"][0]["id"]
    assert paged_body["matches"][0]["id"] != first_id

    filtered_paged = await client.get(
        LIST_URL, params={"status": "scheduled", "limit": 10, "offset": 20}
    )
    assert filtered_paged.status_code == 200
    assert filtered_paged.json()["meta"]["page"] == 3


async def test_soft_deleted_matches_are_excluded_even_with_matching_status(
    client, session
):
    team_a, team_b = _make_teams(session)
    match_service = build_match_service(session)
    deleted_match = match_service.create_match(
        external_code=f"api-{uuid.uuid4().hex[:8]}",
        match_format="T20",
        match_status="completed",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )
    deleted_match.deleted_at = text("now()")
    session.commit()

    plain = await client.get(LIST_URL)
    completed = await client.get(LIST_URL, params={"status": "completed"})
    for response in (plain, completed):
        assert response.status_code == 200
        assert deleted_match.external_code not in {
            m["id"] for m in response.json()["matches"]
        }


async def test_invalid_query_parameters_return_422(client, session):
    for params in (
        {"status": "invalid"},
        {"limit": 0},
        {"limit": 101},
        {"limit": "abc"},
        {"offset": -1},
    ):
        response = await client.get(LIST_URL, params=params)
        assert response.status_code == 422, params
        assert "matches" not in response.json()


async def test_health_and_auth_endpoints_remain_unaffected(client, session):
    health = await client.get("/api/health")
    assert health.status_code == 200 and health.json() == {"status": "ok"}

    email = f"fan-{uuid.uuid4().hex[:10]}@example.com"
    signup = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "password123", "name": "Cricket Fan"},
    )
    login = await client.post(
        "/api/auth/login", json={"email": email, "password": "password123"}
    )
    assert signup.status_code == 201 and "token" in signup.json()
    assert login.status_code == 200 and set(login.json()) == {"token", "user"}
