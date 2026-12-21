"""PostgreSQL integration tests for the Phase 2 initial migration.

These tests run ONLY against a dedicated ``krikbuzz_test`` database, never
against the developer's normal ``krikbuzz`` database:

- the test database is (re)created from scratch, the Alembic migration is
  applied there programmatically, and every scenario asserts live
  PostgreSQL behaviour (deferred FKs, constraint triggers, generated
  columns, CHECK constraints, soft delete, hard-delete prevention);
- the developer database and its data are never touched, no downgrade is
  executed anywhere, and no volume is removed.

If the local PostgreSQL container is unreachable, the suite skips with a
clear reason instead of failing.
"""

import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, delete, func, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models import (
    Ball,
    Base,
    ChatMessage,
    Innings,
    Match,
    MatchPlayer,
    MatchTeam,
    Player,
    Prediction,
    Team,
    User,
)

TEST_DB_NAME = "krikbuzz_test"


def _url_for(database: str):
    url = make_url(get_settings().effective_database_url())
    return url.set(database=database)


def _url_string(url) -> str:
    # str(URL) masks the password with '***'; the migration override needs
    # the real credentials, so render explicitly without masking.
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def migrated_engine():
    """Create the dedicated test database, apply the migration, yield engine."""
    admin_url = _url_for("postgres")
    try:
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL unavailable; migration tests skipped. ({exc.orig})")
        raise

    test_url = _url_string(_url_for(TEST_DB_NAME))
    import os

    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = test_url
    engine = create_engine(test_url)
    try:
        cfg = Config("alembic.ini")
        command.upgrade(cfg, "head")
        yield engine
    finally:
        engine.dispose()
        os.environ.pop("KRIKBUZZ_MIGRATION_DATABASE_URL", None)
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture()
def session_factory(migrated_engine):
    return sessionmaker(bind=migrated_engine, expire_on_commit=False)


@pytest.fixture()
def session(session_factory):
    db = session_factory()
    yield db
    db.rollback()
    db.close()


def _error_text(excinfo) -> str:
    value = excinfo.value
    parts = [str(value), str(getattr(value, "orig", ""))]
    return " ".join(parts)


class Fixtures:
    """Row builders producing isolated, uniquely keyed scenario data."""

    def __init__(self, db):
        self.db = db
        self.tag = uuid.uuid4().hex[:8]
        self.seq = 0

    def team(self, name):
        # short_name must be globally unique even when two teams in the same
        # scenario share a two-letter prefix (e.g. PredA/PredB).
        unique_short = (
            f"{name[:2].upper()}{self.tag[:3]}{uuid.uuid4().hex[:3]}"[:10]
        )
        team = Team(name=f"{name}-{self.tag}", short_name=unique_short)
        self.db.add(team)
        self.db.flush()
        return team

    def user(self, name="fan"):
        user = User(
            email=f"{name}-{self.tag}@example.com",
            password_hash="argon2id-hash",
            display_name=name,
        )
        self.db.add(user)
        self.db.flush()
        return user

    def match(self, team_a, team_b, code="match"):
        match = Match(
            external_code=f"{code}-{self.tag}",
            format="T20",
            team_a_id=team_a.id,
            team_b_id=team_b.id,
            overs_limit=20,
        )
        self.db.add(match)
        self.db.flush()
        self.db.add_all(
            [
                MatchTeam(match_id=match.id, team_id=team_a.id),
                MatchTeam(match_id=match.id, team_id=team_b.id),
            ]
        )
        self.db.flush()
        return match

    def squad(self, match, team, count=3):
        rows = []
        for index in range(count):
            player = Player(
                team_id=team.id,
                name=f"P{index}-{self.tag}-{match.id}",
                role="all_rounder",
            )
            self.db.add(player)
            self.db.flush()
            row = MatchPlayer(
                match_id=match.id, team_id=team.id, player_id=player.id
            )
            self.db.add(row)
            self.db.flush()
            rows.append(row)
        return rows

    def innings(self, match, batting_team, bowling_team, number=1):
        innings = Innings(
            match_id=match.id,
            innings_no=number,
            batting_team_id=batting_team.id,
            bowling_team_id=bowling_team.id,
        )
        self.db.add(innings)
        self.db.flush()
        return innings

    def next_sequence(self):
        self.seq += 1
        return self.seq

    def ball(self, innings, no_flush=False, **kwargs):
        row = Ball(
            match_id=innings.match_id,
            innings_id=innings.id,
            sequence_no=self.next_sequence(),
            over_number=kwargs.get("over_number", 1),
            delivery_number_in_over=kwargs.get("delivery_number_in_over"),
            is_delivery=kwargs.get("is_delivery", True),
            batter_id=kwargs.get("batter_id"),
            non_striker_id=kwargs.get("non_striker_id"),
            bowler_id=kwargs.get("bowler_id"),
            runs_batter=kwargs.get("runs_batter", 0),
            extras_wides=kwargs.get("extras_wides", 0),
            extras_noballs=kwargs.get("extras_noballs", 0),
            extras_byes=kwargs.get("extras_byes", 0),
            extras_leg_byes=kwargs.get("extras_leg_byes", 0),
            extras_penalty=kwargs.get("extras_penalty", 0),
            scoring_team_id=kwargs.get("scoring_team_id"),
            wicket_type=kwargs.get("wicket_type"),
            player_out_id=kwargs.get("player_out_id"),
            fielder_id=kwargs.get("fielder_id"),
        )
        self.db.add(row)
        if not no_flush:
            self.db.flush()
        return row


def _full_scenario(db):
    """Valid match with squad, innings, deliveries, prediction and chat."""
    fx = Fixtures(db)
    team_a = fx.team("Alpha")
    team_b = fx.team("Beta")
    user = fx.user("ravi")
    match = fx.match(team_a, team_b)
    batters = fx.squad(match, team_a, count=3)
    bowlers = fx.squad(match, team_b, count=1)
    innings = fx.innings(match, team_a, team_b)
    legal = fx.ball(
        innings,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=1,
        runs_batter=4,
    )
    wide = fx.ball(
        innings,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=2,
        extras_wides=1,
    )
    prediction = Prediction(
        user_id=user.id,
        match_id=match.id,
        innings_id=innings.id,
        over_number=1,
        bucket=2,
    )
    db.add(prediction)
    chat = ChatMessage(
        user_id=user.id, match_id=match.id, content="What an over!"
    )
    db.add(chat)
    db.commit()
    return fx, team_a, team_b, match, innings, legal, wide, user


# ----------------------------------------------------------------------
# A. Schema creation
# ----------------------------------------------------------------------
def test_migration_creates_all_ten_tables(migrated_engine):
    inspector = inspect(migrated_engine)
    created = set(inspector.get_table_names()) - {"alembic_version"}
    assert created == {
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
    }


def test_migration_applied_revision_is_head(migrated_engine):
    with migrated_engine.connect() as connection:
        version = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()
    assert version == "k2_phase2_initial"


def test_deferred_membership_fks_and_triggers_exist(migrated_engine):
    with migrated_engine.connect() as connection:
        defs = connection.execute(
            text(
                "SELECT conname, pg_get_constraintdef(oid) "
                "FROM pg_constraint WHERE conrelid = 'matches'::regclass"
            )
        ).fetchall()
        triggers = connection.execute(
            text(
                "SELECT tgname, pg_get_triggerdef(oid) "
                "FROM pg_trigger WHERE NOT tgisinternal"
            )
        ).fetchall()
    deferred = {name for name, definition in defs if "DEFERRABLE INITIALLY DEFERRED" in definition}
    assert {
        "fk_matches_team_a_match_teams",
        "fk_matches_team_b_match_teams",
        "fk_matches_toss_winner_match_teams",
        "fk_matches_winner_match_teams",
    } <= deferred
    names = {name for name, _ in triggers}
    assert {
        "trg_matches_no_hard_delete",
        "trg_match_teams_exactly_two",
        "trg_matches_teams_immutable",
    } <= names


def test_match_owned_foreign_keys_are_restrictive(migrated_engine):
    with migrated_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT conname, confdeltype FROM pg_constraint WHERE contype = 'f'"
            )
        ).fetchall()
    cascades = [name for name, action in rows if action == "c"]
    assert set(cascades) == {"fk_predictions_user", "fk_chat_messages_user"}


# ----------------------------------------------------------------------
# B. Soft deletion
# ----------------------------------------------------------------------
def test_soft_delete_preserves_all_related_records(session):
    _, _, _, match, innings, legal, wide, user = _full_scenario(session)
    counts_before = {
        "match_teams": session.query(MatchTeam).filter_by(match_id=match.id).count(),
        "match_players": session.query(MatchPlayer).filter_by(match_id=match.id).count(),
        "innings": session.query(Innings).filter_by(match_id=match.id).count(),
        "balls": session.query(Ball).filter_by(match_id=match.id).count(),
        "predictions": session.query(Prediction).filter_by(match_id=match.id).count(),
        "chat": session.query(ChatMessage).filter_by(match_id=match.id).count(),
    }
    assert counts_before["balls"] == 2

    match.deleted_at = func.now()
    session.commit()

    counts_after = {
        "match_teams": session.query(MatchTeam).filter_by(match_id=match.id).count(),
        "match_players": session.query(MatchPlayer).filter_by(match_id=match.id).count(),
        "innings": session.query(Innings).filter_by(match_id=match.id).count(),
        "balls": session.query(Ball).filter_by(match_id=match.id).count(),
        "predictions": session.query(Prediction).filter_by(match_id=match.id).count(),
        "chat": session.query(ChatMessage).filter_by(match_id=match.id).count(),
    }
    assert counts_after == counts_before
    historical = session.scalar(
        select(Match).where(Match.id == match.id, Match.deleted_at.is_not(None))
    )
    assert historical is not None
    assert session.get(Innings, innings.id) is not None
    assert session.get(Ball, legal.id) is not None
    assert session.get(Ball, wide.id) is not None

    # Restoration: setting deleted_at back to NULL reactivates the match
    # without touching any related historical record.
    match.deleted_at = None
    session.commit()
    active = session.scalar(
        select(Match).where(Match.id == match.id, Match.deleted_at.is_(None))
    )
    assert active is not None
    restored_counts = {
        "match_teams": session.query(MatchTeam).filter_by(match_id=match.id).count(),
        "match_players": session.query(MatchPlayer).filter_by(match_id=match.id).count(),
        "innings": session.query(Innings).filter_by(match_id=match.id).count(),
        "balls": session.query(Ball).filter_by(match_id=match.id).count(),
        "predictions": session.query(Prediction).filter_by(match_id=match.id).count(),
        "chat": session.query(ChatMessage).filter_by(match_id=match.id).count(),
    }
    assert restored_counts == counts_before


# ----------------------------------------------------------------------
# C. Hard deletion protection
# ----------------------------------------------------------------------
def test_physical_delete_of_match_with_children_is_blocked(session):
    _, _, _, match, *_ = _full_scenario(session)
    with pytest.raises(DBAPIError) as excinfo:
        session.execute(delete(Match).where(Match.id == match.id))
        session.commit()
    assert "prohibited" in _error_text(excinfo)
    session.rollback()
    assert session.get(Match, match.id) is not None
    assert session.query(Ball).filter_by(match_id=match.id).count() == 2


def test_physical_delete_of_childless_match_is_blocked(session):
    fx = Fixtures(session)
    team_a = fx.team("Gamma")
    team_b = fx.team("Delta")
    match = fx.match(team_a, team_b)
    session.commit()  # valid two-team match, no innings/balls/predictions/chat
    with pytest.raises(DBAPIError) as excinfo:
        session.execute(delete(Match).where(Match.id == match.id))
        session.commit()
    assert "prohibited" in _error_text(excinfo)
    session.rollback()
    assert session.get(Match, match.id) is not None


# ----------------------------------------------------------------------
# D. Match-team integrity
# ----------------------------------------------------------------------
def test_third_participating_team_is_rejected(session):
    fx = Fixtures(session)
    team_a = fx.team("Epsilon")
    team_b = fx.team("Zeta")
    team_c = fx.team("Eta")
    match = fx.match(team_a, team_b)
    session.commit()
    session.add(MatchTeam(match_id=match.id, team_id=team_c.id))
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    assert "exactly two participating teams" in _error_text(excinfo)
    session.rollback()
    assert session.query(MatchTeam).filter_by(match_id=match.id).count() == 2


def test_removing_participating_team_is_rejected(session):
    fx = Fixtures(session)
    team_a = fx.team("Theta")
    team_b = fx.team("Iota")
    match = fx.match(team_a, team_b)
    session.commit()
    victim = (
        session.query(MatchTeam).filter_by(match_id=match.id).first()
    )
    session.delete(victim)
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    combined = _error_text(excinfo)
    assert (
        "exactly two participating teams" in combined
        or "violates foreign key constraint" in combined
    )
    session.rollback()
    assert session.query(MatchTeam).filter_by(match_id=match.id).count() == 2


def test_foreign_participating_team_is_rejected(session):
    fx = Fixtures(session)
    team_a = fx.team("Kappa")
    team_b = fx.team("Lambda")
    team_c = fx.team("Mu")
    match = fx.match(team_a, team_b)
    session.commit()
    row = session.query(MatchTeam).filter_by(match_id=match.id).first()
    row.team_id = team_c.id
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    combined = _error_text(excinfo)
    assert (
        "exactly two participating teams" in combined
        or "outside team_a/team_b" in combined
        or "violates foreign key constraint" in combined
    )
    session.rollback()


def test_moving_participation_between_matches_validates_both(session):
    fx = Fixtures(session)
    team_a = fx.team("Nu")
    team_b = fx.team("Xi")
    match_one = fx.match(team_a, team_b, code="move-one")
    match_two = fx.match(team_a, team_b, code="move-two")
    session.commit()
    row = (
        session.query(MatchTeam)
        .filter_by(match_id=match_one.id, team_id=team_a.id)
        .one()
    )
    row.match_id = match_two.id
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    combined = _error_text(excinfo)
    assert (
        "participating teams" in combined
        or "pk_match_teams" in combined
        or "violates foreign key constraint" in combined
    )
    session.rollback()
    for match in (match_one, match_two):
        assert session.query(MatchTeam).filter_by(match_id=match.id).count() == 2


def test_participating_teams_are_immutable_after_creation(session):
    fx = Fixtures(session)
    team_a = fx.team("Omicron")
    team_b = fx.team("Pi")
    team_c = fx.team("Rho")
    match = fx.match(team_a, team_b)
    session.commit()
    match.team_a_id = team_c.id
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    combined = _error_text(excinfo)
    assert (
        "immutable" in combined
        or "outside team_a/team_b" in combined
        or "exactly two participating teams" in combined
        or "violates foreign key constraint" in combined
    )
    session.rollback()


def test_atomic_creation_with_deferred_constraints_succeeds(session):
    fx = Fixtures(session)
    team_a = fx.team("Sigma")
    team_b = fx.team("Tau")
    match = Match(
        external_code=f"atomic-{fx.tag}",
        format="T20",
        team_a_id=team_a.id,
        team_b_id=team_b.id,
    )
    session.add(match)
    session.flush()
    # Deferred composite FKs are unsatisfied until both rows exist; both are
    # added inside the same transaction, and COMMIT validates everything.
    session.add_all(
        [
            MatchTeam(match_id=match.id, team_id=team_a.id),
            MatchTeam(match_id=match.id, team_id=team_b.id),
        ]
    )
    session.commit()
    assert session.query(MatchTeam).filter_by(match_id=match.id).count() == 2


# ----------------------------------------------------------------------
# E. Cricket delivery integrity
# ----------------------------------------------------------------------
def test_delivery_types_and_generated_columns(session):
    fx = Fixtures(session)
    team_a = fx.team("Upsilon")
    team_b = fx.team("Phi")
    match = fx.match(team_a, team_b)
    batters = fx.squad(match, team_a, count=2)
    bowlers = fx.squad(match, team_b, count=1)
    innings = fx.innings(match, team_a, team_b)

    legal = fx.ball(
        innings,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=1,
        runs_batter=4,
    )
    wide = fx.ball(
        innings,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=2,
        extras_wides=1,
    )
    no_ball = fx.ball(
        innings,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=3,
        extras_noballs=1,
        runs_batter=2,
    )
    retired_hurt = fx.ball(
        innings,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=4,
        wicket_type="retired_hurt",
        player_out_id=batters[0].player_id,
    )
    session.commit()

    session.refresh(legal)
    session.refresh(wide)
    session.refresh(no_ball)
    session.refresh(retired_hurt)
    assert legal.is_legal is True and legal.batter_faced is True and legal.total_runs == 4
    assert wide.is_legal is False and wide.batter_faced is False and wide.total_runs == 1
    assert no_ball.is_legal is False and no_ball.batter_faced is True and no_ball.total_runs == 3
    # NULL wicket_type must evaluate dismissed to FALSE, not NULL: the
    # stored expression is "wicket_type IS NOT NULL AND <> 'retired_hurt'".
    assert legal.dismissed is False
    assert wide.dismissed is False
    assert no_ball.dismissed is False
    assert retired_hurt.dismissed is False


def test_retired_out_counts_as_dismissal(session):
    fx = Fixtures(session)
    team_a = fx.team("Chi")
    team_b = fx.team("Psi")
    match = fx.match(team_a, team_b)
    batters = fx.squad(match, team_a, count=2)
    bowlers = fx.squad(match, team_b, count=1)
    innings = fx.innings(match, team_a, team_b)
    row = fx.ball(
        innings,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=1,
        wicket_type="retired_out",
        player_out_id=batters[0].player_id,
    )
    session.commit()
    session.refresh(row)
    assert row.dismissed is True


def test_standalone_penalty_events_both_directions(session):
    fx = Fixtures(session)
    team_a = fx.team("AlphaP")
    team_b = fx.team("BetaP")
    match = fx.match(team_a, team_b)
    innings = fx.innings(match, team_a, team_b)
    batting_side = fx.ball(
        innings,
        over_number=1,
        is_delivery=False,
        extras_penalty=5,
        scoring_team_id=team_a.id,
    )
    fielding_side = fx.ball(
        innings,
        over_number=1,
        is_delivery=False,
        extras_penalty=5,
        scoring_team_id=team_b.id,
    )
    session.commit()
    session.refresh(batting_side)
    session.refresh(fielding_side)
    assert batting_side.total_runs == 5 and batting_side.is_legal is False
    assert fielding_side.total_runs == 5 and fielding_side.is_legal is False
    assert batting_side.batter_faced is False and fielding_side.batter_faced is False


def test_invalid_event_combinations_are_rejected(session):
    fx = Fixtures(session)
    team_a = fx.team("InvalidA")
    team_b = fx.team("InvalidB")
    match = fx.match(team_a, team_b)
    batters = fx.squad(match, team_a, count=2)
    bowlers = fx.squad(match, team_b, count=1)
    innings = fx.innings(match, team_a, team_b)

    # Delivery carrying penalty runs (insert without flush so the CHECK
    # violation surfaces inside the expected-raise block).
    fx.ball(
        innings,
        no_flush=True,
        batter_id=batters[0].player_id,
        non_striker_id=batters[1].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=1,
        extras_penalty=5,
    )
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    assert "balls_event_state" in _error_text(excinfo)
    session.rollback()

    # Standalone penalty naming a bowler.
    fx.ball(
        innings,
        no_flush=True,
        over_number=2,
        is_delivery=False,
        extras_penalty=5,
        scoring_team_id=team_a.id,
        bowler_id=bowlers[0].player_id,
    )
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    assert "balls_event_state" in _error_text(excinfo)
    session.rollback()

    # Delivery missing the non-striker.
    fx.ball(
        innings,
        no_flush=True,
        batter_id=batters[0].player_id,
        bowler_id=bowlers[0].player_id,
        delivery_number_in_over=1,
        over_number=3,
    )
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    assert "balls_event_state" in _error_text(excinfo)
    session.rollback()


def test_unique_prediction_and_email_uniqueness_enforced(session):
    fx = Fixtures(session)
    team_a = fx.team("PredA")
    team_b = fx.team("PredB")
    user = fx.user("dup")
    match = fx.match(team_a, team_b)
    innings = fx.innings(match, team_a, team_b)
    session.add(
        Prediction(
            user_id=user.id,
            match_id=match.id,
            innings_id=innings.id,
            over_number=1,
            bucket=1,
        )
    )
    session.commit()
    session.add(
        Prediction(
            user_id=user.id,
            match_id=match.id,
            innings_id=innings.id,
            over_number=1,
            bucket=3,
        )
    )
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    assert "uq_predictions_user_innings_over" in _error_text(excinfo)
    session.rollback()

    session.add(
        User(
            email=user.email.upper(),
            password_hash="argon2id-hash",
            display_name="case-clone",
        )
    )
    with pytest.raises(DBAPIError) as excinfo:
        session.commit()
    assert "uq_users_email_lower" in _error_text(excinfo)
    session.rollback()
