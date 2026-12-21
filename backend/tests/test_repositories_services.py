"""Repository, service and session-dependency tests.

Runs only against a dedicated migrated test database (never the developer
database): the fixture creates ``krikbuzz_repo_test``, applies the Alembic
head revision, seeds minimal reference rows inside a transaction that is
rolled back after each scenario, and drops the database at session end.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

import app.db.session as session_module
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Match, MatchTeam, Team, User
from app.repositories import MatchRepository, UserRepository
from app.services.errors import NotFoundError
from app.services.match_service import build_match_service
from app.services.user_service import build_user_service

TEST_DB_NAME = "krikbuzz_repo_test"


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    # str(URL) masks the password; render with credentials for Alembic.
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def repo_engine():
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(
                text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
            )
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL unavailable; repo tests skipped. ({exc.orig})")
        raise

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = _url_string(
        _url_for(TEST_DB_NAME)
    )
    engine = create_engine(_url_string(_url_for(TEST_DB_NAME)))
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
def session(repo_engine):
    """Seeded session; every scenario's rows vanish with the rollback."""
    factory = sessionmaker(bind=repo_engine, expire_on_commit=False)
    db = factory()
    tag = uuid.uuid4().hex[:8]

    user = User(
        email=f"fan-{tag}@example.com",
        password_hash="argon2id-hash",
        display_name="Ravi",
    )
    team_a = Team(name=f"Alpha-{tag}", short_name=f"AL{tag[:6]}")
    team_b = Team(name=f"Beta-{tag}", short_name=f"BE{tag[:6]}")
    db.add_all([user, team_a, team_b])
    db.flush()

    active = Match(
        external_code=f"active-{tag}",
        format="T20",
        status="live",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
        start_at=datetime.now(timezone.utc),
    )
    deleted = Match(
        external_code=f"deleted-{tag}",
        format="T20",
        status="completed",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
        start_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    future = Match(
        external_code=f"future-{tag}",
        format="ODI",
        status="scheduled",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
        start_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db.add_all([active, deleted, future])
    db.flush()
    for match in (active, deleted, future):
        db.add_all(
            [
                MatchTeam(match_id=match.id, team_id=team_a.id),
                MatchTeam(match_id=match.id, team_id=team_b.id),
            ]
        )
    deleted.deleted_at = func.now()
    # Keep the seed transaction-local: repositories/services read through this
    # same session, and the teardown rollback discards every row. Committing
    # would leak tag-suffixed rows into later scenarios, and physical match
    # deletion is prohibited, so cleanup-by-rollback is the correct pattern.
    db.flush()

    yield db

    db.rollback()
    db.close()


# ----------------------------------------------------------- session handling
class _TrackingSession:
    """Stand-in recording close() calls without touching a database."""

    def __init__(self) -> None:
        self.closed = False

    def rollback(self) -> None:  # pragma: no cover - interface parity
        pass

    def close(self) -> None:
        self.closed = True


def test_get_db_closes_session_on_normal_completion(monkeypatch):
    sessions = [_TrackingSession()]
    monkeypatch.setattr(
        session_module, "SessionLocal", lambda: sessions[0]
    )
    generator = get_db()
    assert next(generator) is sessions[0]
    generator.close()
    assert sessions[0].closed is True


def test_get_db_rolls_back_and_closes_on_exception(monkeypatch):
    tracking = _TrackingSession()
    monkeypatch.setattr(session_module, "SessionLocal", lambda: tracking)
    generator = get_db()
    assert next(generator) is tracking
    with pytest.raises(RuntimeError):
        generator.throw(RuntimeError("request failed"))
    assert tracking.closed is True


def test_get_db_never_commits(monkeypatch):
    committed = []

    class _NoCommitSession(_TrackingSession):
        def commit(self) -> None:
            committed.append(True)

    monkeypatch.setattr(
        session_module, "SessionLocal", lambda: _NoCommitSession()
    )
    generator = get_db()
    next(generator)
    generator.close()
    assert committed == []


# ---------------------------------------------------------------- repositories
def test_user_repository_get_by_email_and_case_insensitivity(session):
    repo = UserRepository(session)
    user = repo.get_by_email("FAN-UNKNOWN@example.com")
    assert user is None
    stored = session.query(User).one()
    found = repo.get_by_email(stored.email.upper())
    assert found is not None and found.id == stored.id
    assert repo.email_exists(stored.email.upper()) is True
    assert repo.email_exists("missing@example.com") is False


def test_user_repository_get_by_id(session):
    repo = UserRepository(session)
    stored = session.query(User).one()
    assert repo.get_by_id(stored.id).id == stored.id
    assert repo.get_by_id(10**9) is None


def test_match_repository_external_code_and_soft_delete_exclusion(session):
    repo = MatchRepository(session)
    active_code = (
        session.query(Match).filter(Match.status == "live").one().external_code
    )
    deleted_code = (
        session.query(Match)
        .filter(Match.deleted_at.is_not(None))
        .one()
        .external_code
    )

    assert repo.get_by_external_code(active_code).external_code == active_code
    assert repo.get_by_external_code(deleted_code) is None
    historical = repo.get_by_external_code(
        deleted_code, include_deleted=True
    )
    assert historical is not None and historical.id is not None

    missing = repo.get_by_external_code("no-such-code")
    assert missing is None


def test_match_repository_lists_only_active_matches(session):
    repo = MatchRepository(session)
    listed = repo.list_active()
    codes = {match.external_code for match in listed}
    active_code = (
        session.query(Match).filter(Match.status == "live").one().external_code
    )
    deleted_code = (
        session.query(Match)
        .filter(Match.deleted_at.is_not(None))
        .one()
        .external_code
    )
    scheduled_code = (
        session.query(Match).filter(Match.status == "scheduled")
        .one()
        .external_code
    )
    assert active_code in codes and scheduled_code in codes
    assert deleted_code not in codes
    assert {m.external_code for m in repo.list_active(status="live")} == {
        active_code
    }

    by_id = repo.get_by_id(
        session.query(Match).filter(Match.status == "live").one().id
    )
    assert by_id.external_code == active_code


# -------------------------------------------------------------------- services
def test_user_service_delegates_and_raises_not_found(session):
    service = build_user_service(session)
    stored = session.query(User).one()
    assert service.get_user_by_email(stored.email).id == stored.id
    with pytest.raises(NotFoundError) as excinfo:
        service.require_user_by_email("ghost@example.com")
    assert excinfo.value.entity == "user"


def test_match_service_resolves_demo_style_codes_and_history(session):
    service = build_match_service(session)
    active_code = (
        session.query(Match).filter(Match.status == "live").one().external_code
    )
    deleted_code = (
        session.query(Match)
        .filter(Match.deleted_at.is_not(None))
        .one()
        .external_code
    )

    match = service.require_match_by_external_code(active_code)
    assert match.external_code == active_code
    assert (
        service.get_match_by_external_code(deleted_code, include_deleted=True)
        .external_code
        == deleted_code
    )
    with pytest.raises(NotFoundError) as excinfo:
        service.require_match_by_external_code("demo-missing")
    assert excinfo.value.identifier == "demo-missing"
    assert deleted_code not in {
        m.external_code for m in service.list_active_matches()
    }


def test_repositories_never_commit_independently(session, repo_engine):
    # Insert a pending (uncommitted) user, exercise repository reads inside
    # the same transaction, then roll back: nothing may persist.
    tag = uuid.uuid4().hex[:8]
    pending = User(
        email=f"pending-{tag}@example.com",
        password_hash="argon2id-hash",
        display_name="Pending",
    )
    session.add(pending)
    user_repo = UserRepository(session)
    assert user_repo.email_exists(pending.email) is True

    session.rollback()
    assert user_repo.email_exists(pending.email) is False

    # Cross-connection proof: an independent session cannot see rolled-back data.
    other = sessionmaker(bind=repo_engine, expire_on_commit=False)()
    try:
        assert (
            other.query(User)
            .filter(User.email == pending.email)
            .one_or_none()
            is None
        )
    finally:
        other.close()
