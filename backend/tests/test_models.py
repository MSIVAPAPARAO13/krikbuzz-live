"""Model-level tests for the Phase 2 SQLAlchemy schema.

These tests validate declarative metadata only: table/column/constraint
presence, generated-column expressions, composite foreign keys, deferred
constraints and compiled PostgreSQL DDL fragments. They never create tables
or touch the database, so no PostgreSQL constraint or trigger behaviour is
claimed to be verified here.
"""

import sqlalchemy.dialects.postgresql as pgdialect
from sqlalchemy.schema import CreateTable
from sqlalchemy.schema import UniqueConstraint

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


def unique_constraints(table):
    return {
        uq.name: set(uq.columns.keys())
        for uq in table.constraints
        if isinstance(uq, UniqueConstraint)
    }


def server_default_text(table, column_name):
    default = table.c[column_name].server_default
    assert default is not None
    return default.arg.text


def test_all_ten_tables_registered_exactly_once():
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    assert len(Base.metadata.tables) == len(EXPECTED_TABLES)


def test_shared_metadata_has_no_duplicate_definitions():
    names = sorted(Base.metadata.tables)
    assert len(names) == len(set(names))


def test_user_email_role_and_functional_unique_index():
    users = User.__table__
    assert users.c.email.nullable is False
    assert users.c.password_hash.nullable is False
    assert server_default_text(users, "role") == "'fan'"
    functional = [ix for ix in users.indexes if ix.name == "uq_users_email_lower"]
    assert len(functional) == 1
    assert functional[0].unique is True


def test_delivery_ordinal_column_and_no_legacy_name():
    balls = Ball.__table__
    assert "delivery_number_in_over" in balls.c
    assert "ball_in_over" not in balls.c
    assert balls.c.delivery_number_in_over.nullable is True


def test_generated_scoring_columns():
    def norm(expr):
        return " ".join(str(expr).split())

    balls = Ball.__table__
    assert norm(balls.c.is_legal.computed.sqltext) == norm(
        "is_delivery AND extras_wides = 0 AND extras_noballs = 0"
    )
    assert norm(balls.c.batter_faced.computed.sqltext) == norm(
        "is_delivery AND extras_wides = 0"
    )
    assert norm(balls.c.dismissed.computed.sqltext) == norm(
        "wicket_type IS NOT NULL AND wicket_type <> 'retired_hurt'"
    )
    assert "extras_penalty" in norm(balls.c.total_runs.computed.sqltext)


def test_ball_foreign_keys_and_cascades():
    balls = Ball.__table__
    fk_constraints = balls.foreign_key_constraints

    by_name = {fk.name: fk for fk in fk_constraints}
    assert by_name["fk_balls_match"].ondelete == "CASCADE"

    innings_fk = by_name["fk_balls_innings_match"]
    assert [col.name for col in innings_fk.columns] == ["innings_id", "match_id"]
    assert [(fk.column.table.name, fk.column.name) for fk in innings_fk.elements] == [
        ("innings", "id"),
        ("innings", "match_id"),
    ]

    scoring_fk = by_name["fk_balls_scoring_team_match_teams"]
    assert [col.name for col in scoring_fk.columns] == ["match_id", "scoring_team_id"]

    participant_fks = [
        "fk_balls_batter_match_players",
        "fk_balls_non_striker_match_players",
        "fk_balls_bowler_match_players",
        "fk_balls_player_out_match_players",
        "fk_balls_fielder_match_players",
    ]
    for name in participant_fks:
        fk = by_name[name]
        assert [col.name for col in fk.columns] == ["match_id", fk.columns[1].name]
        assert fk.ondelete == "CASCADE"
        assert [(fk.column.table.name, fk.column.name) for fk in fk.elements] == [
            ("match_players", "match_id"),
            ("match_players", "player_id"),
        ]


def test_ball_unique_constraints():
    uniques = unique_constraints(Ball.__table__)
    assert uniques["uq_balls_match_sequence"] == {"match_id", "sequence_no"}
    assert uniques["uq_balls_delivery_position"] == {
        "innings_id",
        "over_number",
        "delivery_number_in_over",
    }


def test_prediction_unique_key_and_constraints():
    preds = Prediction.__table__
    uniques = unique_constraints(preds)
    assert uniques["uq_predictions_user_innings_over"] == {
        "user_id",
        "innings_id",
        "over_number",
    }
    assert preds.c.bucket.nullable is False
    assert server_default_text(preds, "points_awarded") == "0"


def test_chat_moderation_and_content_constraints():
    chat = ChatMessage.__table__
    assert server_default_text(chat, "moderation_status") == "'approved'"
    assert chat.c.content.nullable is False


def test_players_composite_anchor_and_team_fks():
    anchor = unique_constraints(Player.__table__)
    assert anchor["uq_players_team_id_id"] == {"team_id", "id"}
    assert anchor["uq_players_team_name"] == {"team_id", "name"}


def test_match_teams_composite_primary_key():
    assert set(MatchTeam.__table__.primary_key.columns.keys()) == {
        "match_id",
        "team_id",
    }


def test_matches_deferrable_composite_fks_rendered_in_postgres_ddl():
    ddl = str(CreateTable(Match.__table__).compile(dialect=pgdialect.dialect()))
    assert ddl.count("DEFERRABLE INITIALLY DEFERRED") >= 4
    assert "fk_matches_team_a_match_teams" in ddl
    assert "fk_matches_toss_winner_match_teams" in ddl
    assert "fk_matches_winner_match_teams" in ddl


def test_ball_generated_columns_rendered_in_postgres_ddl():
    ddl = str(CreateTable(Ball.__table__).compile(dialect=pgdialect.dialect()))
    assert ddl.count("GENERATED ALWAYS AS") >= 4
    assert "delivery_number_in_over" in ddl
    assert "ball_in_over" not in ddl


def test_innings_composite_anchor_and_team_membership_fks():
    innings = Innings.__table__
    anchor = unique_constraints(innings)
    assert anchor["uq_innings_id_match"] == {"id", "match_id"}
    by_name = {fk.name: fk for fk in innings.foreign_key_constraints}
    for name in ("fk_innings_batting_team", "fk_innings_bowling_team"):
        fk = by_name[name]
        assert [col.name for col in fk.columns] == ["match_id", fk.columns[1].name]
        assert [(fk.column.table.name, fk.column.name) for fk in fk.elements] == [
            ("match_teams", "match_id"),
            ("match_teams", "team_id"),
        ]


def test_match_player_squad_unique_and_anchors():
    mp = MatchPlayer.__table__
    assert unique_constraints(mp)["uq_match_players_squad"] == {
        "match_id",
        "player_id",
    }
    by_name = {fk.name: fk for fk in mp.foreign_key_constraints}
    assert [col.name for col in by_name["fk_match_players_match_team"].columns] == [
        "match_id",
        "team_id",
    ]
    assert [col.name for col in by_name["fk_match_players_player_team"].columns] == [
        "team_id",
        "player_id",
    ]


def test_orm_relationships_configure_cleanly():
    from sqlalchemy.orm import configure_mappers

    configure_mappers()
    assert set(User.__mapper__.relationships.keys()) >= {"predictions", "chat_messages"}
    assert set(Match.__mapper__.relationships.keys()) >= {
        "innings",
        "balls",
        "predictions",
        "chat_messages",
        "match_teams",
        "match_players",
    }
    assert set(Team.__mapper__.relationships.keys()) >= {"players"}
    assert set(Player.__mapper__.relationships.keys()) >= {"team"}
