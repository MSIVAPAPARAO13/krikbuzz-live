"""Static validation of the Alembic environment and initial migration.

These checks never connect to a database. The offline SQL test renders the
upgrade through Alembic's offline mode against a dummy URL, which exercises
exactly the PostgreSQL DDL that online migrations would run.
"""

import io
import os
import re
from contextlib import redirect_stdout
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[1]
VERSIONS_DIR = BACKEND_DIR / "alembic" / "versions"

EXPECTED_TABLES = {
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


def _migration_source() -> str:
    files = list(VERSIONS_DIR.glob("*.py"))
    assert len(files) == 1, "exactly one revision file is expected at this phase"
    return files[0].read_text(encoding="utf-8")


def _offline_upgrade_sql() -> str:
    os.environ["KRIKBUZZ_MIGRATION_DATABASE_URL"] = (
        "postgresql+psycopg://offline:offline@localhost:5432/offline"
    )
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            command.upgrade(cfg, "head", sql=True)
        return buffer.getvalue()
    finally:
        os.environ.pop("KRIKBUZZ_MIGRATION_DATABASE_URL", None)


def test_single_initial_revision_with_stable_id():
    source = _migration_source()
    assert 'revision: str = "k2_phase2_initial"' in source
    assert 'down_revision: Union[str, None] = None' in source


def test_migration_declares_required_triggers_and_no_deletion_guard():
    source = _migration_source()
    for token in (
        "krikbuzz_forbid_match_deletion",
        "trg_matches_no_hard_delete",
        "krikbuzz_assert_match_teams_valid",
        "trg_match_teams_exactly_two",
        "krikbuzz_assert_match_teams_stable",
        "trg_matches_teams_immutable",
        "op.create_foreign_key",
    ):
        assert token in source
    assert "parent-absent" not in source


def test_offline_sql_creates_all_tables_in_dependency_safe_order():
    sql = _offline_upgrade_sql()
    positions = {
        table: sql.index(f'CREATE TABLE {table}')
        for table in EXPECTED_TABLES
        if f"CREATE TABLE {table}" in sql
    }
    assert set(positions) == EXPECTED_TABLES
    order = [
        "teams",
        "users",
        "players",
        "matches",
        "match_teams",
        "innings",
        "match_players",
        "predictions",
        "chat_messages",
        "balls",
    ]
    sequence = [positions[table] for table in order]
    assert sequence == sorted(sequence)


def test_offline_sql_contains_deferred_membership_fks_and_triggers():
    sql = _offline_upgrade_sql()
    deferred = re.findall(r"DEFERRABLE INITIALLY DEFERRED", sql)
    # Four composite membership FKs plus two deferred constraint triggers.
    assert len(deferred) == 6
    for fk in (
        "fk_matches_team_a_match_teams",
        "fk_matches_team_b_match_teams",
        "fk_matches_toss_winner_match_teams",
        "fk_matches_winner_match_teams",
    ):
        assert (
            f"ALTER TABLE matches ADD CONSTRAINT {fk} " in sql
            or f'ALTER TABLE matches ADD CONSTRAINT "{fk}" ' in sql
        )
    assert sql.count("CREATE TRIGGER trg_matches_no_hard_delete") == 1
    assert sql.count("CREATE CONSTRAINT TRIGGER trg_match_teams_exactly_two") == 1
    assert sql.count("CREATE CONSTRAINT TRIGGER trg_matches_teams_immutable") == 1


def test_offline_sql_preserves_generated_columns_and_cricket_columns():
    sql = _offline_upgrade_sql()
    generated = re.findall(r"GENERATED ALWAYS AS", sql)
    # Nine identity PKs plus four stored scoring expressions.
    assert len(generated) == 13
    for expr in (
        "is_delivery AND extras_wides = 0 AND extras_noballs = 0",
        "is_delivery AND extras_wides = 0",
        "wicket_type IS NOT NULL AND wicket_type <> 'retired_hurt'",
    ):
        assert expr in sql
    assert "delivery_number_in_over" in sql
    assert "ck_balls_balls_event_state" in sql


def test_offline_sql_uses_restrictive_deletion_for_match_owned_references():
    sql = _offline_upgrade_sql()
    assert sql.count("ON DELETE CASCADE") == 2  # user-owned references only
    assert sql.count("ON DELETE RESTRICT") >= 25
    assert "parent-absent" not in sql
    assert "deleted_at" in sql
