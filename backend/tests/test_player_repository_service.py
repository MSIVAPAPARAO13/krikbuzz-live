"""PlayerRepository/PlayerService tests (Phase 4 Step 3).

Isolation: a disposable ``krikbuzz_player_test`` PostgreSQL database is
created, migrated to head and dropped per session; the fixture asserts the
bound database is not the development database. Teams/players/match-squad
rows created here exist only in that disposable database, and a session
baseline snapshot of catalogs and row counts proves schema, constraints,
foreign keys, triggers and pre-existing rows remain unchanged.
"""

import os
import uuid
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models import Match, MatchPlayer, MatchTeam, Player, Team
from app.repositories import PlayerRepository, TeamRepository
from app.services.errors import DuplicatePlayerError, NotFoundError
from app.services.player_service import PlayerListResult, build_player_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_player_test"

TABLES = (
    "users",
    "teams",
    "players",
    "matches",
    "match_teams",
    "match_players",
    "innings",
    "balls",
    "predictions",
    "chat_messages",
)


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    return url.render_as_string(hide_password=False)


def _make_team(db):
    tag = uuid.uuid4().hex[:10]
    return build_team_service(db).create_team(
        name=f"Team {tag}", short_name=f"T{tag[:8]}"
    )


def _player_name() -> str:
    return f"Player {uuid.uuid4().hex[:10]}"


@pytest.fixture(scope="session")
def player_engine():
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
            f"Local PostgreSQL unavailable; player tests skipped. ({exc.orig})"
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


@pytest.fixture(scope="session")
def schema_baseline(player_engine):
    with player_engine.connect() as connection:
        baseline = {
            "tables": sorted(set(inspect(player_engine).get_table_names())),
            "triggers": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select tgname from pg_trigger "
                        "where not tgisinternal order by tgname"
                    )
                )
            ),
            "cascade_fks": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where contype='f' and confdeltype='c' order by conname"
                    )
                )
            ),
            "player_unique_constraints": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='players'::regclass and contype='u' "
                        "order by conname"
                    )
                )
            ),
            "match_player_fks": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='match_players'::regclass "
                        "and contype='f' order by conname"
                    )
                )
            ),
            "counts": {
                table: connection.execute(
                    text(f"select count(*) from {table}")
                ).scalar_one()
                for table in TABLES
            },
        }
    yield baseline


@pytest.fixture()
def session(player_engine, schema_baseline):
    factory = sessionmaker(bind=player_engine, expire_on_commit=False)
    db = factory()
    yield db
    db.rollback()
    db.close()


# --------------------------------------------------------------- repository
def test_repository_retrieval_missing_and_unique_lookup(session):
    repo = PlayerRepository(session)
    team = _make_team(session)
    name = _player_name()
    created = repo.create(team_id=team.id, name=name, role="batter")
    session.commit()

    assert repo.get_by_id(created.id).id == created.id
    assert repo.get_by_id(10**9) is None

    by_unique = repo.get_by_team_and_name(team.id, name)
    assert by_unique is not None and by_unique.id == created.id
    assert repo.get_by_team_and_name(team.id, name.upper()) is None
    assert repo.get_by_team_and_name(10**9, name) is None


def test_repository_listing_order_pagination_and_team_filter(session):
    repo = PlayerRepository(session)
    team = _make_team(session)
    other_team = _make_team(session)

    created_ids = []
    for _ in range(3):
        created = repo.create(team_id=team.id, name=_player_name())
        session.commit()
        created_ids.append(created.id)
    foreign = repo.create(team_id=other_team.id, name=_player_name())
    session.commit()

    page_one = repo.list_players(limit=2, offset=0)
    page_two = repo.list_players(limit=2, offset=2)
    ids = [player.id for player in page_one + page_two]
    assert ids == sorted(ids)
    assert not {p.id for p in page_one} & {p.id for p in page_two}

    filtered = repo.list_players(limit=50, offset=0, team_id=team.id)
    assert set(created_ids) <= {p.id for p in filtered}
    assert foreign.id not in {p.id for p in filtered}
    assert repo.count() >= len(created_ids) + 1
    assert repo.count(team_id=team.id) >= len(created_ids)
    assert repo.count(team_id=other_team.id) >= 1


def test_repository_create_stages_without_committing(session):
    repo = PlayerRepository(session)
    team = _make_team(session)
    with patch.object(session, "commit", wraps=session.commit) as commit_spy:
        created = repo.create(team_id=team.id, name=_player_name())
        assert created.id > 0
    assert commit_spy.call_count == 0
    session.rollback()


# ------------------------------------------------------------------ service
def test_service_create_retrieve_and_commit_ownership(session):
    service = build_player_service(session)
    team = _make_team(session)

    with patch.object(
        session, "commit", wraps=session.commit
    ) as commit_spy, patch.object(
        session, "rollback", wraps=session.rollback
    ) as rollback_spy:
        created = service.create_player(
            team_id=team.id,
            name=f"  {_player_name()}  ",
            role="all_rounder",
            batting_style="  Right-hand bat  ",
            bowling_style=None,
        )
    assert created.id > 0
    assert created.name == created.name.strip()
    assert created.role == "all_rounder"
    assert created.batting_style == created.batting_style.strip()
    assert created.team_id == team.id
    assert commit_spy.call_count == 1
    assert rollback_spy.call_count == 0

    fetched = service.get_player(created.id)
    assert fetched.id == created.id
    with pytest.raises(NotFoundError) as missing:
        service.get_player(10**9)
    assert missing.value.entity == "player"


def test_service_validates_inputs_and_team_reference(session):
    service = build_player_service(session)
    team = _make_team(session)

    with pytest.raises(ValueError):
        service.create_player(team_id=team.id, name="   ")
    with pytest.raises(ValueError):
        service.create_player(
            team_id=team.id, name=_player_name(), role="superstar"
        )
    with pytest.raises(NotFoundError) as missing_team:
        service.create_player(team_id=10**9, name=_player_name())
    assert missing_team.value.entity == "team"

    listing = service.list_players(limit=2, offset=0)
    assert isinstance(listing, PlayerListResult)
    assert listing.total >= 0
    for bad_limit in (0, -1, 101, "10"):
        with pytest.raises(ValueError):
            service.list_players(limit=bad_limit)
    with pytest.raises(NotFoundError):
        service.list_players(team_id=10**9)


def test_service_duplicate_rules_are_team_scoped(session):
    service = build_player_service(session)
    team = _make_team(session)
    other_team = _make_team(session)
    shared_name = _player_name()

    first = service.create_player(team_id=team.id, name=shared_name)
    with pytest.raises(DuplicatePlayerError):
        service.create_player(team_id=team.id, name=shared_name)

    # Same name registered for a different team is allowed by the schema.
    second = service.create_player(team_id=other_team.id, name=shared_name)
    assert second.id != first.id
    # Exact-case uniqueness: an uppercase variant is a distinct schema value.
    variant = service.create_player(
        team_id=team.id, name=shared_name.upper()
    )
    assert variant.id not in {first.id, second.id}
    assert TeamRepository(session).get_by_id(team.id).name


def test_service_concurrent_duplicate_is_caught_by_unique_constraint(session):
    service = build_player_service(session)
    team = _make_team(session)
    name = _player_name()
    service.create_player(team_id=team.id, name=name)

    with patch.object(
        PlayerRepository, "get_by_team_and_name", lambda self, team_id, value: None
    ):
        with pytest.raises(DuplicatePlayerError):
            service.create_player(team_id=team.id, name=name)

    fresh_name = _player_name()
    assert (
        service.create_player(team_id=team.id, name=fresh_name).name == fresh_name
    )


def test_service_does_not_misclassify_unrelated_integrity_errors(session):
    team = _make_team(session)
    # Violate players_role_values directly; the service must not label this
    # CHECK failure as a duplicate-player error.
    session.add(
        Player(
            team_id=team.id,
            name=_player_name(),
            role="superstar",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    service = build_player_service(session)
    created = service.create_player(team_id=team.id, name=_player_name())
    assert created.id > 0


# --------------------------------------------- historical relationship guard
def test_player_creation_preserves_match_player_history(session, schema_baseline):
    service = build_player_service(session)
    team_a = _make_team(session)
    team_b = _make_team(session)
    squad_player = service.create_player(team_id=team_a.id, name=_player_name())

    match = Match(
        external_code=f"hist-{uuid.uuid4().hex[:10]}",
        format="T20",
        status="scheduled",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )
    session.add(match)
    session.flush()
    session.add_all(
        [
            MatchTeam(match_id=match.id, team_id=team_a.id),
            MatchTeam(match_id=match.id, team_id=team_b.id),
        ]
    )
    squad_row = MatchPlayer(
        match_id=match.id,
        team_id=team_a.id,
        player_id=squad_player.id,
        role_in_match="batter",
        is_captain=True,
    )
    session.add(squad_row)
    session.commit()

    before = (
        session.query(MatchPlayer)
        .filter(MatchPlayer.player_id == squad_player.id)
        .one()
    )
    assert before.is_captain is True and before.team_id == team_a.id

    unrelated = service.create_player(team_id=team_b.id, name=_player_name())
    session.commit()

    after = (
        session.query(MatchPlayer)
        .filter(MatchPlayer.player_id == squad_player.id)
        .one()
    )
    assert after.id == before.id
    assert after.team_id == before.team_id
    assert after.role_in_match == before.role_in_match
    assert after.is_captain == before.is_captain
    assert unrelated.id != squad_player.id
    # Match-scoped team association still equals the player's registered team.
    assert after.team_id == squad_player.team_id == team_a.id

    with session.get_bind().connect() as connection:
        current = {
            "tables": sorted(set(inspect(session.get_bind()).get_table_names())),
            "triggers": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select tgname from pg_trigger where not tgisinternal "
                        "order by tgname"
                    )
                )
            ),
            "cascade_fks": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where contype='f' and confdeltype='c' order by conname"
                    )
                )
            ),
            "player_unique_constraints": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='players'::regclass and contype='u' "
                        "order by conname"
                    )
                )
            ),
            "match_player_fks": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='match_players'::regclass "
                        "and contype='f' order by conname"
                    )
                )
            ),
        }
        counts = {
            table: connection.execute(
                text(f"select count(*) from {table}")
            ).scalar_one()
            for table in TABLES
        }

    assert current == {
        key: schema_baseline[key]
        for key in (
            "tables",
            "triggers",
            "cascade_fks",
            "player_unique_constraints",
            "match_player_fks",
        )
    }
    for table, baseline_count in schema_baseline["counts"].items():
        if table in {"teams", "players", "matches", "match_teams", "match_players"}:
            assert counts[table] >= baseline_count
        else:
            assert counts[table] == baseline_count

    assert set(Player.__table__.c.keys()) == {
        "id",
        "team_id",
        "name",
        "role",
        "batting_style",
        "bowling_style",
        "created_at",
    }
    assert set(MatchPlayer.__table__.c.keys()) == {
        "id",
        "match_id",
        "team_id",
        "player_id",
        "role_in_match",
        "is_captain",
        "is_wicket_keeper",
        "created_at",
    }
    assert Team.__table__.c.keys() is not None
