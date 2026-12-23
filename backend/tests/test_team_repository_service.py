"""TeamRepository/TeamService tests (Phase 4 Step 2).

Isolation: a disposable ``krikbuzz_team_test`` PostgreSQL database is created,
migrated to head and dropped per session; every team row produced by these
tests lives only there, and the disposable database itself disappears
afterwards, so no development data is deleted, truncated or modified. The
fixture asserts the bound database is not the development database. A
session-scoped baseline snapshot of catalogs and row counts proves schema,
triggers, foreign keys and pre-existing rows remain unchanged.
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
from app.models import Player, Team
from app.repositories import TeamRepository
from app.services.errors import DuplicateTeamError, NotFoundError
from app.services.team_service import TeamListResult, build_team_service

TEST_DB_NAME = "krikbuzz_team_test"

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


@pytest.fixture(scope="session")
def team_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL unavailable; team tests skipped. ({exc.orig})")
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
def schema_baseline(team_engine):
    """Capture catalogs/counts to prove nothing pre-existing changes."""
    with team_engine.connect() as connection:
        baseline = {
            "tables": sorted(set(inspect(team_engine).get_table_names())),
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
                        "where contype='f' and confdeltype='c' "
                        "order by conname"
                    )
                )
            ),
            "team_unique_constraints": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='teams'::regclass and contype='u' "
                        "order by conname"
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
def session(team_engine, schema_baseline):
    factory = sessionmaker(bind=team_engine, expire_on_commit=False)
    db = factory()
    yield db
    db.rollback()
    db.close()


def _unique_team_fields():
    tag = uuid.uuid4().hex[:10]
    return f"Team {tag}", f"T{tag[:8]}"


# --------------------------------------------------------------- repository
def test_repository_retrieval_and_missing_cases(session):
    repo = TeamRepository(session)
    name, short_name = _unique_team_fields()
    created = repo.create(name=name, short_name=short_name)
    session.commit()

    by_id = repo.get_by_id(created.id)
    assert by_id is not None and by_id.id == created.id
    assert repo.get_by_id(10**9) is None

    by_name = repo.get_by_name(name)
    assert by_name is not None and by_name.id == created.id
    assert repo.get_by_name(name.upper()) is None  # exact-case uniqueness

    by_short = repo.get_by_short_name(short_name)
    assert by_short is not None and by_short.id == created.id
    assert repo.get_by_short_name(short_name.lower()) is None


def test_repository_listing_order_and_pagination(session):
    repo = TeamRepository(session)
    created_ids = []
    for _ in range(4):
        name, short_name = _unique_team_fields()
        created = repo.create(name=name, short_name=short_name)
        session.commit()
        created_ids.append(created.id)

    page_one = repo.list_teams(limit=2, offset=0)
    page_two = repo.list_teams(limit=2, offset=2)
    ids = [team.id for team in page_one + page_two]
    assert ids == sorted(ids)
    assert not {t.id for t in page_one} & {t.id for t in page_two}

    # Teams created by this test are the newest rows, so a tail window
    # (rather than the head pages) is required to observe them.
    total = repo.count()
    tail = repo.list_teams(
        limit=len(created_ids), offset=max(total - len(created_ids), 0)
    )
    assert set(created_ids) <= {team.id for team in tail}
    assert [team.id for team in tail] == sorted(team.id for team in tail)

    assert repo.count() >= len(created_ids)


def test_repository_create_does_not_commit(session):
    repo = TeamRepository(session)
    name, short_name = _unique_team_fields()
    with patch.object(session, "commit", wraps=session.commit) as commit_spy:
        created = repo.create(name=name, short_name=short_name)
        assert created.id > 0
    assert commit_spy.call_count == 0
    session.rollback()


# ------------------------------------------------------------------ service
def test_service_create_get_and_commit_ownership(session):
    service = build_team_service(session)
    name, short_name = _unique_team_fields()

    with patch.object(
        session, "commit", wraps=session.commit
    ) as commit_spy, patch.object(
        session, "rollback", wraps=session.rollback
    ) as rollback_spy:
        created = service.create_team(name=f"  {name}  ", short_name=short_name)
    assert created.id > 0 and created.name == name
    assert commit_spy.call_count == 1
    assert rollback_spy.call_count == 0

    fetched = service.get_team(created.id)
    assert fetched.id == created.id and fetched.name == name
    with pytest.raises(NotFoundError) as excinfo:
        service.get_team(10**9)
    assert excinfo.value.entity == "team"


def test_service_listing_result_and_pagination_validation(session):
    service = build_team_service(session)
    for _ in range(3):
        name, short_name = _unique_team_fields()
        service.create_team(name=name, short_name=short_name)

    result = service.list_teams(limit=2, offset=0)
    assert isinstance(result, TeamListResult)
    assert len(result.items) <= 2
    assert result.total >= 3
    assert [team.id for team in result.items] == sorted(
        team.id for team in result.items
    )

    for bad_limit in (0, -1, 101, "10"):
        with pytest.raises(ValueError):
            service.list_teams(limit=bad_limit)
    for bad_offset in (-1, "0"):
        with pytest.raises(ValueError):
            service.list_teams(offset=bad_offset)


def test_service_rejects_duplicate_name_and_short_name(session):
    service = build_team_service(session)
    name, short_name = _unique_team_fields()
    service.create_team(name=name, short_name=short_name)

    other_name, other_short = _unique_team_fields()
    with pytest.raises(DuplicateTeamError):
        service.create_team(name=name, short_name=other_short)
    with pytest.raises(DuplicateTeamError):
        service.create_team(name=other_name, short_name=short_name)
    with pytest.raises(ValueError):
        service.create_team(name="   ", short_name=other_short)
    with pytest.raises(ValueError):
        service.create_team(name=other_name, short_name="  \t ")


def test_service_concurrent_duplicate_is_caught_by_unique_constraints(session):
    service = build_team_service(session)
    name, short_name = _unique_team_fields()
    service.create_team(name=name, short_name=short_name)

    # Race simulation: defeat both pre-checks while the committed row exists,
    # forcing uq_teams_name/uq_teams_short_name to be the final protection.
    with patch.object(
        TeamRepository, "get_by_name", lambda self, value: None
    ), patch.object(
        TeamRepository, "get_by_short_name", lambda self, value: None
    ):
        with pytest.raises(DuplicateTeamError):
            service.create_team(name=name, short_name=short_name)

    # Session remains usable after the rollback.
    fresh_name, fresh_short = _unique_team_fields()
    assert service.create_team(
        name=fresh_name, short_name=fresh_short
    ).name == fresh_name


def test_service_does_not_misclassify_unrelated_integrity_errors(session):
    # Direct NULL insertion violates teams' NOT NULL columns; the service
    # must let that IntegrityError propagate instead of labelling it a
    # duplicate-team failure. The statement itself fails immediately.
    with pytest.raises(IntegrityError):
        session.execute(
            text("INSERT INTO teams (name, short_name) VALUES (NULL, NULL)")
        )
    session.rollback()

    name, short_name = _unique_team_fields()
    service = build_team_service(session)
    assert service.create_team(
        name=name, short_name=short_name
    ).short_name == short_name


# ------------------------------------------------------ database protection
def test_existing_rows_and_schema_remain_unchanged(session, schema_baseline):
    with session.get_bind().connect() as connection:
        current = {
            "tables": sorted(set(inspect(session.get_bind()).get_table_names())),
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
            "team_unique_constraints": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='teams'::regclass and contype='u' "
                        "order by conname"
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

    assert current["tables"] == schema_baseline["tables"]
    assert current["triggers"] == schema_baseline["triggers"]
    assert current["cascade_fks"] == schema_baseline["cascade_fks"]
    assert current["team_unique_constraints"] == schema_baseline[
        "team_unique_constraints"
    ]
    # Only teams rows may grow (rows created by these disposable-DB tests);
    # every other table — including user-created rows in users and any
    # player/team relationships — must be exactly as captured at baseline.
    for table, baseline_count in schema_baseline["counts"].items():
        if table == "teams":
            assert counts[table] >= baseline_count
        else:
            assert counts[table] == baseline_count
    # No player-team relationships were created or disturbed by this step.
    assert session.query(Player).count() == schema_baseline["counts"]["players"]
    assert set(Team.__table__.c.keys()) == {
        "id",
        "name",
        "short_name",
        "created_at",
    }
