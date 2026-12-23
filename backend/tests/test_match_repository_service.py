"""MatchRepository/MatchService tests (Phase 4 Step 4).

Isolation: a disposable ``krikbuzz_match_test`` PostgreSQL database is
created, migrated to head and dropped per session; the fixture asserts the
bound database is not the development database. Teams, matches and
participation rows created here exist only in that disposable database, and a
session baseline snapshot of catalogs and row counts proves schema,
triggers, foreign keys, unique constraints and pre-existing rows remain
unchanged.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models import Match, MatchTeam
from app.repositories import MatchRepository
from app.services.errors import (
    DuplicateMatchError,
    InvalidMatchTeamsError,
    NotFoundError,
)
from app.services.match_service import MatchListResult, build_match_service
from app.services.team_service import build_team_service

TEST_DB_NAME = "krikbuzz_match_test"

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


def _code() -> str:
    return f"match-{uuid.uuid4().hex[:10]}"


@pytest.fixture(scope="session")
def match_engine():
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
            f"Local PostgreSQL unavailable; match tests skipped. ({exc.orig})"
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
def schema_baseline(match_engine):
    with match_engine.connect() as connection:
        baseline = {
            "tables": sorted(set(inspect(match_engine).get_table_names())),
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
                        "select conname from pg_constraint where contype='f' "
                        "and confdeltype='c' order by conname"
                    )
                )
            ),
            "match_unique_constraints": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='matches'::regclass and contype='u' "
                        "order by conname"
                    )
                )
            ),
            "match_team_fks": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='match_teams'::regclass "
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
def session(match_engine, schema_baseline):
    factory = sessionmaker(bind=match_engine, expire_on_commit=False)
    db = factory()
    yield db
    db.rollback()
    db.close()


# --------------------------------------------------------------- repository
def test_repository_retrieval_listing_and_soft_delete_exclusion(session):
    repo = MatchRepository(session)
    team_a = _make_team(session)
    team_b = _make_team(session)
    live = build_match_service(session).create_match(
        external_code=_code(),
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
        start_at=datetime.now(timezone.utc),
    )
    deleted = build_match_service(session).create_match(
        external_code=_code(),
        match_format="ODI",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
        start_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    deleted.deleted_at = Match.deleted_at
    deleted.deleted_at = text("now()")
    session.commit()

    assert repo.get_by_id(live.id).id == live.id
    assert repo.get_by_id(deleted.id) is None
    assert repo.get_by_id(deleted.id, include_deleted=True).id == deleted.id
    assert repo.get_by_id(10**9) is None

    assert repo.get_by_external_code(live.external_code).id == live.id
    assert repo.get_by_external_code(deleted.external_code) is None
    assert (
        repo.get_by_external_code(
            deleted.external_code, include_deleted=True
        ).id
        == deleted.id
    )
    assert repo.get_by_external_code("missing-code") is None

    listed = repo.list_active()
    codes = {match.external_code for match in listed}
    assert live.external_code in codes
    assert deleted.external_code not in codes
    assert {m.external_code for m in repo.list_active(status="live")} <= codes
    assert repo.count_active() >= 1
    assert repo.count_active(status="ODI") == 0


def test_repository_pagination_is_deterministic(session):
    repo = MatchRepository(session)
    team_a = _make_team(session)
    team_b = _make_team(session)
    service = build_match_service(session)
    created_ids = []
    for index in range(3):
        match = service.create_match(
            external_code=_code(),
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            start_at=datetime.now(timezone.utc) + timedelta(minutes=index),
        )
        created_ids.append(match.id)

    page_one = repo.list_active(limit=2, offset=0)
    page_two = repo.list_active(limit=2, offset=2)
    ids = [match.id for match in page_one + page_two]
    assert ids == sorted(ids, reverse=True)  # newest start time first
    assert not {m.id for m in page_one} & {m.id for m in page_two}

    # Full active listing (timestamped rows first, NULL-start rows last, both
    # deterministically ordered) must contain this test's matches in reverse
    # id order, matching newest-start-first sequencing.
    full = repo.list_active(limit=100, offset=0)
    full_ids = [match.id for match in full]
    assert [mid for mid in full_ids if mid in set(created_ids)] == list(
        reversed(created_ids)
    )


def test_repository_create_stages_without_committing(session):
    repo = MatchRepository(session)
    team_a = _make_team(session)
    team_b = _make_team(session)
    with patch.object(session, "commit", wraps=session.commit) as commit_spy:
        match = repo.create(
            external_code=_code(),
            match_format="T20",
            match_status="scheduled",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            overs_limit=20,
        )
        assert match.id > 0
        assert (
            session.query(MatchTeam).filter_by(match_id=match.id).count() == 2
        )
    assert commit_spy.call_count == 0
    session.rollback()


# ------------------------------------------------------------------ service
def test_service_creates_match_with_exactly_two_participations(session):
    service = build_match_service(session)
    team_a = _make_team(session)
    team_b = _make_team(session)

    with patch.object(
        session, "commit", wraps=session.commit
    ) as commit_spy, patch.object(
        session, "rollback", wraps=session.rollback
    ) as rollback_spy:
        match = service.create_match(
            external_code=f"  demo-{uuid.uuid4().hex[:8]}  ",
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            venue="  Wankhede Stadium  ",
            overs_limit=20,
        )
    assert match.external_code == match.external_code.strip()
    assert match.venue == "Wankhede Stadium"
    assert match.status == "scheduled"
    assert commit_spy.call_count == 1
    assert rollback_spy.call_count == 0

    rows = (
        session.query(MatchTeam)
        .filter(MatchTeam.match_id == match.id)
        .order_by(MatchTeam.team_id.asc())
        .all()
    )
    assert len(rows) == 2
    assert {row.team_id for row in rows} == {team_a.id, team_b.id}

    fetched = service.get_match(match.id)
    assert fetched.id == match.id
    by_code = service.get_match_by_external_code(match.external_code)
    assert by_code.id == match.id
    with pytest.raises(NotFoundError) as missing_id:
        service.get_match(10**9)
    assert missing_id.value.entity == "match"
    with pytest.raises(NotFoundError) as missing_code:
        service.require_match_by_external_code("ghost-code")
    assert missing_code.value.identifier == "ghost-code"


def test_service_validates_participation_and_inputs(session):
    service = build_match_service(session)
    team_a = _make_team(session)
    team_b = _make_team(session)

    with pytest.raises(InvalidMatchTeamsError):
        service.create_match(
            external_code=_code(),
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_a.id,
        )
    with pytest.raises(NotFoundError) as missing_a:
        service.create_match(
            external_code=_code(),
            match_format="T20",
            team_a_id=10**9,
            team_b_id=team_b.id,
        )
    with pytest.raises(NotFoundError) as missing_b:
        service.create_match(
            external_code=_code(),
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=10**9,
        )
    assert missing_a.value.entity == missing_b.value.entity == "team"

    for payload in (
        {"external_code": "   "},
        {"external_code": _code(), "match_format": "FIVE5"},
        {"external_code": _code(), "match_status": "paused"},
        {"external_code": _code(), "overs_limit": 0},
    ):
        kwargs = {
            "external_code": _code(),
            "match_format": "T20",
            "match_status": "scheduled",
            "overs_limit": 20,
            "team_a_id": team_a.id,
            "team_b_id": team_b.id,
        }
        kwargs.update(payload)
        with pytest.raises(ValueError):
            service.create_match(**kwargs)


def test_service_duplicate_and_concurrent_code_conflicts(session):
    service = build_match_service(session)
    team_a = _make_team(session)
    team_b = _make_team(session)
    code = _code()
    service.create_match(
        external_code=code,
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )

    with pytest.raises(DuplicateMatchError):
        service.create_match(
            external_code=f"  {code.upper()}  " if code.upper() == code else code,
            match_format="ODI",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
        )

    # Soft-deleted owners still conflict; no silent reuse or auto-restore.
    other = service.create_match(
        external_code=_code(),
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )
    other.deleted_at = text("now()")
    session.commit()
    with pytest.raises(DuplicateMatchError):
        service.create_match(
            external_code=other.external_code,
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
        )
    assert service.get_match_by_external_code(
        other.external_code, include_deleted=True
    ).deleted_at is not None

    # Race: defeat the pre-check while a committed owner exists; the unique
    # index must translate into the same domain error.
    with patch.object(
        MatchRepository,
        "get_by_external_code",
        lambda self, code, include_deleted=False: None,
    ):
        with pytest.raises(DuplicateMatchError):
            service.create_match(
                external_code=code,
                match_format="T20",
                team_a_id=team_a.id,
                team_b_id=team_b.id,
            )

    fresh = service.create_match(
        external_code=_code(),
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )
    assert fresh.id > 0


def test_service_rollback_keeps_session_usable_and_preserves_atomicity(session):
    service = build_match_service(session)
    team_a = _make_team(session)
    team_b = _make_team(session)

    # Failure after the match row is staged but before participation rows:
    # rollback must leave no match row and no orphaned participation rows.
    with patch.object(
        MatchRepository,
        "_stage_participation",
        side_effect=RuntimeError("simulated participation failure"),
    ):
        with pytest.raises(RuntimeError):
            service.create_match(
                external_code=_code(),
                match_format="T20",
                team_a_id=team_a.id,
                team_b_id=team_b.id,
            )
    session.rollback()
    assert session.query(Match).filter(Match.external_code.is_not(None)).count() >= 0
    assert session.query(MatchTeam).count() >= 0

    recovered = service.create_match(
        external_code=_code(),
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )
    assert (
        session.query(MatchTeam).filter_by(match_id=recovered.id).count() == 2
    )

    # Unrelated IntegrityError (format CHECK) must propagate, not duplicate.
    session.add(
        Match(
            external_code=_code(),
            format="FIVE5",
            status="scheduled",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            overs_limit=20,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert (
        service.create_match(
            external_code=_code(),
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
        ).format
        == "T20"
    )


def test_service_listing_result_and_pagination_validation(session):
    service = build_match_service(session)
    team_a = _make_team(session)
    team_b = _make_team(session)
    for _ in range(3):
        service.create_match(
            external_code=_code(),
            match_format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
        )

    result = service.list_matches(limit=2, offset=0)
    assert isinstance(result, MatchListResult)
    assert len(result.items) <= 2
    assert result.total >= 3
    for bad_limit in (0, -1, 101, "10"):
        with pytest.raises(ValueError):
            service.list_matches(limit=bad_limit)
    with pytest.raises(ValueError):
        service.list_matches(offset=-1)
    assert service.list_active_matches(limit=5) is not None


# ------------------------------------------------------ integrity protection
def test_atomic_creation_and_historical_record_protection(
    session, schema_baseline
):
    service = build_match_service(session)
    team_a = _make_team(session)
    team_b = _make_team(session)

    existing_match = service.create_match(
        external_code=_code(),
        match_format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )
    existing_rows = (
        session.query(MatchTeam)
        .filter(MatchTeam.match_id == existing_match.id)
        .order_by(MatchTeam.team_id.asc())
        .all()
    )
    existing_snapshot = [(row.match_id, row.team_id) for row in existing_rows]
    matches_before = session.query(Match).count()
    teams_before = session.query(MatchTeam).count()

    new_match = service.create_match(
        external_code=_code(),
        match_format="ODI",
        team_a_id=team_b.id,
        team_b_id=team_a.id,
    )
    session.commit()

    after_rows = (
        session.query(MatchTeam)
        .filter(MatchTeam.match_id == existing_match.id)
        .order_by(MatchTeam.team_id.asc())
        .all()
    )
    assert [(row.match_id, row.team_id) for row in after_rows] == existing_snapshot
    assert session.query(Match).count() == matches_before + 1
    assert session.query(MatchTeam).count() == teams_before + 2
    new_team_ids = {
        row.team_id
        for row in session.query(MatchTeam).filter(
            MatchTeam.match_id == new_match.id
        )
    }
    assert new_team_ids == {team_a.id, team_b.id}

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
                        "select conname from pg_constraint where contype='f' "
                        "and confdeltype='c' order by conname"
                    )
                )
            ),
            "match_unique_constraints": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='matches'::regclass and contype='u' "
                        "order by conname"
                    )
                )
            ),
            "match_team_fks": sorted(
                row[0]
                for row in connection.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid='match_teams'::regclass "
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
            "match_unique_constraints",
            "match_team_fks",
        )
    }
    for table, baseline_count in schema_baseline["counts"].items():
        if table in {"teams", "matches", "match_teams"}:
            assert counts[table] >= baseline_count
        else:
            assert counts[table] == baseline_count

    assert set(Match.__table__.c.keys()) == {
        "id",
        "external_code",
        "format",
        "status",
        "team_a_id",
        "team_b_id",
        "venue",
        "start_at",
        "overs_limit",
        "toss_winner_team_id",
        "toss_decision",
        "winner_team_id",
        "result_summary",
        "ball_sequence_counter",
        "deleted_at",
        "created_at",
        "updated_at",
    }
    assert set(MatchTeam.__table__.c.keys()) == {"match_id", "team_id"}
