"""phase 2 initial schema: ten approved tables plus integrity triggers

Revision ID: k2_phase2_initial
Revises: None
Create Date: 2026-12-21

Contents and ordering:
- Foundational reference tables first: teams, users, players.
- ``matches`` is created WITHOUT its four composite match-team foreign keys,
  because those reference ``match_teams`` (mutual dependency cycle).
- ``match_teams`` is created next; its plain FKs to ``matches`` and ``teams``
  are immediate and satisfiable.
- The four composite membership FKs (team_a/team_b/toss_winner/winner) are
  added afterwards with ALTER TABLE and remain DEFERRABLE INITIALLY DEFERRED
  so atomic match creation (match row, then its two match_teams rows, then
  COMMIT) validates them at commit time.
- Dependent tables follow: innings, match_players, predictions,
  chat_messages, balls. Composite FKs are inline here because every
  referenced table (and its unique anchor) already exists.
- Finally the deferred constraint triggers for match-team integrity, the
  matches team_a/team_b immutability trigger, and the BEFORE DELETE trigger
  that enforces SOFT DELETE ONLY for matches.

Cricket integrity carried by the ``balls`` table:
- identity PKs everywhere; BIGINT ids;
- ``delivery_number_in_over`` is the attempted-delivery ordinal (wides and
  no-balls included), never a legal-ball tally;
- stored generated columns ``is_legal``, ``batter_faced``, ``total_runs`` and
  ``dismissed`` (retired_hurt excluded, retired_out included);
- the exhaustive delivery-versus-standalone-penalty CHECK
  (``ck_balls_balls_event_state``);
- standalone penalty events carry ``scoring_team_id`` only.

Downgrade is DESTRUCTIVE: it removes triggers/functions and drops the entire
initial schema including all data. It must never be run against a database
whose data is needed.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "k2_phase2_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Foundational reference tables (no dependencies among them except
    #    players -> teams).
    # ------------------------------------------------------------------
    op.create_table(
        "teams",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("short_name", sa.String(length=10), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
        sa.UniqueConstraint("name", name="uq_teams_name"),
        sa.UniqueConstraint("short_name", name="uq_teams_short_name"),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=50), nullable=False),
        sa.Column(
            "role",
            sa.String(length=10),
            server_default=sa.text("'fan'"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "email ~ '^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$'",
            name=op.f("ck_users_users_email_format"),
        ),
        sa.CheckConstraint(
            "role IN ('fan', 'admin')", name=op.f("ck_users_users_role_values")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    # Case-insensitive email uniqueness (functional unique index).
    op.create_index(
        "uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True
    )

    op.create_table(
        "players",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("team_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=True),
        sa.Column("batting_style", sa.String(length=30), nullable=True),
        sa.Column("bowling_style", sa.String(length=30), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IS NULL OR role IN ('batter', 'bowler', 'all_rounder', 'wicket_keeper')",
            name=op.f("ck_players_players_role_values"),
        ),
        sa.ForeignKeyConstraint(
            ["team_id"], ["teams.id"], name="fk_players_team", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_players")),
        # Composite anchor for match_players(team_id, player_id).
        sa.UniqueConstraint("team_id", "id", name="uq_players_team_id_id"),
        sa.UniqueConstraint("team_id", "name", name="uq_players_team_name"),
    )

    # ------------------------------------------------------------------
    # 2. matches WITHOUT the four composite match-team FKs (cycle break).
    #    deleted_at is the soft-delete marker: NULL = active.
    # ------------------------------------------------------------------
    op.create_table(
        "matches",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("external_code", sa.String(length=30), nullable=True),
        sa.Column("format", sa.String(length=10), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'scheduled'"),
            nullable=False,
        ),
        sa.Column("team_a_id", sa.BigInteger(), nullable=False),
        sa.Column("team_b_id", sa.BigInteger(), nullable=False),
        sa.Column("venue", sa.String(length=120), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "overs_limit",
            sa.SmallInteger(),
            server_default=sa.text("20"),
            nullable=False,
        ),
        sa.Column("toss_winner_team_id", sa.BigInteger(), nullable=True),
        sa.Column("toss_decision", sa.String(length=4), nullable=True),
        sa.Column("winner_team_id", sa.BigInteger(), nullable=True),
        sa.Column("result_summary", sa.String(length=200), nullable=True),
        sa.Column(
            "ball_sequence_counter",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "format IN ('T10', 'T20', 'ODI', 'TEST')",
            name=op.f("ck_matches_matches_format_values"),
        ),
        sa.CheckConstraint(
            "status IN ('scheduled', 'live', 'completed', 'abandoned')",
            name=op.f("ck_matches_matches_status_values"),
        ),
        sa.CheckConstraint(
            "overs_limit > 0", name=op.f("ck_matches_matches_overs_limit_positive")
        ),
        sa.CheckConstraint(
            "team_a_id <> team_b_id",
            name=op.f("ck_matches_matches_distinct_participants"),
        ),
        sa.CheckConstraint(
            "toss_decision IS NULL OR toss_decision IN ('bat', 'bowl')",
            name=op.f("ck_matches_matches_toss_decision_values"),
        ),
        sa.ForeignKeyConstraint(
            ["team_a_id"], ["teams.id"], name="fk_matches_team_a", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["team_b_id"], ["teams.id"], name="fk_matches_team_b", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["toss_winner_team_id"],
            ["teams.id"],
            name="fk_matches_toss_winner_team",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["winner_team_id"],
            ["teams.id"],
            name="fk_matches_winner_team",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_matches")),
        sa.UniqueConstraint("external_code", name="uq_matches_external_code"),
    )
    op.create_index("ix_matches_start_at", "matches", ["start_at"], unique=False)
    op.create_index(
        "ix_matches_live",
        "matches",
        ["status"],
        unique=False,
        postgresql_where=sa.text("status = 'live'"),
    )

    # ------------------------------------------------------------------
    # 3. match_teams: composite PK (match_id, team_id) is the membership
    #    anchor referenced by matches/innings/balls/match_players composites.
    # ------------------------------------------------------------------
    op.create_table(
        "match_teams",
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("team_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["match_id"], ["matches.id"], name="fk_match_teams_match", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["team_id"], ["teams.id"], name="fk_match_teams_team", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("match_id", "team_id", name=op.f("pk_match_teams")),
    )

    # ------------------------------------------------------------------
    # 4. The four deferred composite membership FKs (cycle resolution).
    #    DEFERRABLE INITIALLY DEFERRED: validated at COMMIT, which is what
    #    makes atomic match creation possible.
    # ------------------------------------------------------------------
    for fk_name, column in (
        ("fk_matches_team_a_match_teams", "team_a_id"),
        ("fk_matches_team_b_match_teams", "team_b_id"),
        ("fk_matches_toss_winner_match_teams", "toss_winner_team_id"),
        ("fk_matches_winner_match_teams", "winner_team_id"),
    ):
        op.create_foreign_key(
            fk_name,
            "matches",
            "match_teams",
            ["id", column],
            ["match_id", "team_id"],
            deferrable=True,
            initially="DEFERRED",
        )

    # ------------------------------------------------------------------
    # 5. Dependent tables (referenced anchors all exist by now).
    # ------------------------------------------------------------------
    op.create_table(
        "innings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("innings_no", sa.SmallInteger(), nullable=False),
        sa.Column("batting_team_id", sa.BigInteger(), nullable=False),
        sa.Column("bowling_team_id", sa.BigInteger(), nullable=False),
        sa.Column("target_runs", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=12),
            server_default=sa.text("'in_progress'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "innings_no BETWEEN 1 AND 4",
            name=op.f("ck_innings_innings_number_range"),
        ),
        sa.CheckConstraint(
            "batting_team_id <> bowling_team_id",
            name=op.f("ck_innings_innings_distinct_teams"),
        ),
        sa.CheckConstraint(
            "target_runs IS NULL OR target_runs > 0",
            name=op.f("ck_innings_innings_target_runs_positive"),
        ),
        sa.CheckConstraint(
            "status IN ('in_progress', 'completed')",
            name=op.f("ck_innings_innings_status_values"),
        ),
        sa.ForeignKeyConstraint(
            ["match_id"], ["matches.id"], name="fk_innings_match", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "batting_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            name="fk_innings_batting_team",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "bowling_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            name="fk_innings_bowling_team",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_innings")),
        sa.UniqueConstraint("match_id", "innings_no", name="uq_innings_match_number"),
        # Anchor referenced by balls/predictions composite FKs.
        sa.UniqueConstraint("id", "match_id", name="uq_innings_id_match"),
    )

    op.create_table(
        "match_players",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("team_id", sa.BigInteger(), nullable=False),
        sa.Column("player_id", sa.BigInteger(), nullable=False),
        sa.Column("role_in_match", sa.String(length=20), nullable=True),
        sa.Column(
            "is_captain",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "is_wicket_keeper",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_match_players_match",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"],
            ["players.id"],
            name="fk_match_players_player",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            name="fk_match_players_match_team",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["team_id", "player_id"],
            ["players.team_id", "players.id"],
            name="fk_match_players_player_team",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_match_players")),
        # Squad anchor referenced by every player column on balls.
        sa.UniqueConstraint("match_id", "player_id", name="uq_match_players_squad"),
    )

    op.create_table(
        "predictions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("innings_id", sa.BigInteger(), nullable=False),
        sa.Column("over_number", sa.SmallInteger(), nullable=False),
        sa.Column("bucket", sa.SmallInteger(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=10),
            server_default=sa.text("'open'"),
            nullable=False,
        ),
        sa.Column("actual_bucket", sa.SmallInteger(), nullable=True),
        sa.Column(
            "points_awarded",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "over_number > 0", name=op.f("ck_predictions_predictions_over_positive")
        ),
        sa.CheckConstraint(
            "bucket IN (1, 2, 3)", name=op.f("ck_predictions_predictions_bucket_values")
        ),
        sa.CheckConstraint(
            "actual_bucket IS NULL OR actual_bucket IN (1, 2, 3)",
            name=op.f("ck_predictions_predictions_actual_bucket_values"),
        ),
        sa.CheckConstraint(
            "points_awarded BETWEEN 0 AND 10",
            name=op.f("ck_predictions_predictions_points_range"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'locked', 'scored')",
            name=op.f("ck_predictions_predictions_status_values"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_predictions_user", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_predictions_match",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["innings_id", "match_id"],
            ["innings.id", "innings.match_id"],
            name="fk_predictions_innings_match",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_predictions")),
        sa.UniqueConstraint(
            "user_id", "innings_id", "over_number", name="uq_predictions_user_innings_over"
        ),
    )
    op.create_index("ix_predictions_user", "predictions", ["user_id"], unique=False)
    op.create_index(
        "ix_predictions_scoring",
        "predictions",
        ["innings_id", "over_number"],
        unique=False,
        postgresql_where=sa.text("status <> 'scored'"),
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "moderation_status",
            sa.String(length=12),
            server_default=sa.text("'approved'"),
            nullable=False,
        ),
        sa.Column("moderation_reason", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(content) BETWEEN 1 AND 500",
            name=op.f("ck_chat_messages_chat_messages_content_length"),
        ),
        sa.CheckConstraint(
            "moderation_status IN ('approved', 'rejected')",
            name=op.f("ck_chat_messages_chat_messages_moderation_status_values"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_chat_messages_user", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_chat_messages_match",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
    )
    op.create_index(
        "ix_chat_feed", "chat_messages", ["match_id", "created_at"], unique=False
    )
    op.create_index("ix_chat_user", "chat_messages", ["user_id"], unique=False)

    op.create_table(
        "balls",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("innings_id", sa.BigInteger(), nullable=False),
        sa.Column("sequence_no", sa.BigInteger(), nullable=False),
        sa.Column("over_number", sa.SmallInteger(), nullable=False),
        # Attempted-delivery ordinal within the over (wides/no-balls
        # included); NOT a legal-ball tally.
        sa.Column("delivery_number_in_over", sa.SmallInteger(), nullable=True),
        sa.Column(
            "is_delivery",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("batter_id", sa.BigInteger(), nullable=True),
        sa.Column("non_striker_id", sa.BigInteger(), nullable=True),
        sa.Column("bowler_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "runs_batter",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "extras_wides",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "extras_noballs",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "extras_byes",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "extras_leg_byes",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "extras_penalty",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("scoring_team_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "is_legal",
            sa.Boolean(),
            sa.Computed(
                "is_delivery AND extras_wides = 0 AND extras_noballs = 0",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "batter_faced",
            sa.Boolean(),
            sa.Computed("is_delivery AND extras_wides = 0", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "total_runs",
            sa.SmallInteger(),
            sa.Computed(
                "runs_batter + extras_wides + extras_noballs + extras_byes "
                "+ extras_leg_byes + extras_penalty",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("wicket_type", sa.String(length=20), nullable=True),
        sa.Column("player_out_id", sa.BigInteger(), nullable=True),
        sa.Column("fielder_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "dismissed",
            sa.Boolean(),
            sa.Computed(
                "wicket_type IS NOT NULL AND wicket_type <> 'retired_hurt'",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("commentary", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sequence_no > 0 AND over_number > 0 "
            "AND (delivery_number_in_over IS NULL OR delivery_number_in_over > 0)",
            name=op.f("ck_balls_balls_positioning_positive"),
        ),
        sa.CheckConstraint(
            "runs_batter >= 0 AND extras_wides >= 0 AND extras_noballs >= 0 "
            "AND extras_byes >= 0 AND extras_leg_byes >= 0 AND extras_penalty >= 0",
            name=op.f("ck_balls_balls_runs_nonnegative"),
        ),
        sa.CheckConstraint(
            "extras_wides = 0 OR (runs_batter = 0 AND extras_noballs = 0)",
            name=op.f("ck_balls_balls_wide_excludes_bat_runs"),
        ),
        sa.CheckConstraint(
            "extras_byes = 0 OR extras_leg_byes = 0",
            name=op.f("ck_balls_balls_bye_classes_exclusive"),
        ),
        sa.CheckConstraint(
            "(wicket_type IS NULL) = (player_out_id IS NULL)",
            name=op.f("ck_balls_balls_wicket_presence"),
        ),
        sa.CheckConstraint(
            "player_out_id IS NULL OR player_out_id = batter_id "
            "OR player_out_id = non_striker_id",
            name=op.f("ck_balls_balls_player_out_is_participant"),
        ),
        sa.CheckConstraint(
            "wicket_type NOT IN ('bowled', 'caught', 'caught_behind', 'lbw', "
            "'stumped', 'hit_wicket') OR player_out_id = batter_id",
            name=op.f("ck_balls_balls_striker_side_dismissal"),
        ),
        sa.CheckConstraint(
            "wicket_type NOT IN ('caught', 'caught_behind', 'stumped', 'run_out') "
            "OR fielder_id IS NOT NULL",
            name=op.f("ck_balls_balls_fielder_required"),
        ),
        sa.CheckConstraint(
            "wicket_type NOT IN ('bowled', 'lbw', 'hit_wicket', 'retired_hurt', "
            "'retired_out') OR fielder_id IS NULL",
            name=op.f("ck_balls_balls_fielder_forbidden"),
        ),
        sa.CheckConstraint(
            "wicket_type IS NULL OR is_delivery",
            name=op.f("ck_balls_balls_wicket_requires_delivery"),
        ),
        sa.CheckConstraint(
            "(batter_id IS NULL AND non_striker_id IS NULL) "
            "OR batter_id IS DISTINCT FROM non_striker_id",
            name=op.f("ck_balls_balls_batters_distinct"),
        ),
        sa.CheckConstraint(
            "(batter_id IS NULL AND non_striker_id IS NULL AND bowler_id IS NULL) "
            "OR (bowler_id IS DISTINCT FROM batter_id "
            "AND bowler_id IS DISTINCT FROM non_striker_id)",
            name=op.f("ck_balls_balls_bowler_distinct_from_batters"),
        ),
        sa.CheckConstraint(
            "wicket_type IS NULL OR wicket_type IN ('bowled', 'caught', "
            "'caught_behind', 'lbw', 'run_out', 'stumped', 'hit_wicket', "
            "'retired_hurt', 'retired_out', 'obstructing_the_field')",
            name=op.f("ck_balls_balls_wicket_type_values"),
        ),
        sa.CheckConstraint(
            "(is_delivery AND batter_id IS NOT NULL AND non_striker_id IS NOT NULL "
            "AND bowler_id IS NOT NULL AND delivery_number_in_over IS NOT NULL "
            "AND scoring_team_id IS NULL AND extras_penalty = 0) OR "
            "(NOT is_delivery AND batter_id IS NULL AND non_striker_id IS NULL "
            "AND bowler_id IS NULL AND delivery_number_in_over IS NULL "
            "AND scoring_team_id IS NOT NULL AND extras_penalty > 0 "
            "AND extras_wides = 0 AND extras_noballs = 0 AND extras_byes = 0 "
            "AND extras_leg_byes = 0 AND runs_batter = 0 AND wicket_type IS NULL)",
            name=op.f("ck_balls_balls_event_state"),
        ),
        sa.ForeignKeyConstraint(
            ["match_id"], ["matches.id"], name="fk_balls_match", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["innings_id", "match_id"],
            ["innings.id", "innings.match_id"],
            name="fk_balls_innings_match",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "scoring_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            name="fk_balls_scoring_team_match_teams",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "batter_id"],
            ["match_players.match_id", "match_players.player_id"],
            name="fk_balls_batter_match_players",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "non_striker_id"],
            ["match_players.match_id", "match_players.player_id"],
            name="fk_balls_non_striker_match_players",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "bowler_id"],
            ["match_players.match_id", "match_players.player_id"],
            name="fk_balls_bowler_match_players",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "player_out_id"],
            ["match_players.match_id", "match_players.player_id"],
            name="fk_balls_player_out_match_players",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "fielder_id"],
            ["match_players.match_id", "match_players.player_id"],
            name="fk_balls_fielder_match_players",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_balls")),
        sa.UniqueConstraint("match_id", "sequence_no", name="uq_balls_match_sequence"),
        sa.UniqueConstraint(
            "innings_id",
            "over_number",
            "delivery_number_in_over",
            name="uq_balls_delivery_position",
        ),
    )
    op.create_index("ix_balls_batter", "balls", ["batter_id"], unique=False)
    op.create_index("ix_balls_bowler", "balls", ["bowler_id"], unique=False)
    op.create_index(
        "ix_balls_innings_over", "balls", ["innings_id", "over_number"], unique=False
    )

    # ------------------------------------------------------------------
    # 6. Match-team integrity: deferred constraint triggers.
    #    Validated at COMMIT against the transaction's final state, which
    #    is what allows atomic match creation (match + two participation
    #    rows in one transaction) while rejecting one/three-team states,
    #    foreign third teams, participation removal and cross-match row
    #    moves (both affected matches are validated). No deletion guard is
    #    installed because matches are soft-deleted only.
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION krikbuzz_assert_match_teams_valid()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            v_matches bigint[];
            v_match   bigint;
            v_count   bigint;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_matches := ARRAY[NEW.match_id];
            ELSIF TG_OP = 'UPDATE' THEN
                IF OLD.match_id IS DISTINCT FROM NEW.match_id THEN
                    v_matches := ARRAY[NEW.match_id, OLD.match_id];
                ELSE
                    v_matches := ARRAY[NEW.match_id];
                END IF;
            ELSE
                v_matches := ARRAY[OLD.match_id];
            END IF;

            FOREACH v_match IN ARRAY v_matches LOOP
                SELECT COUNT(*) INTO v_count FROM match_teams WHERE match_id = v_match;
                IF v_count <> 2 THEN
                    RAISE EXCEPTION
                        'match % must have exactly two participating teams, found %',
                        v_match, v_count;
                END IF;

                IF EXISTS (
                    SELECT 1 FROM match_teams mt
                    JOIN matches m ON m.id = mt.match_id
                    WHERE mt.match_id = v_match
                      AND mt.team_id NOT IN (m.team_a_id, m.team_b_id)
                ) THEN
                    RAISE EXCEPTION
                        'match % has a participating team outside team_a/team_b',
                        v_match;
                END IF;
            END LOOP;

            RETURN NULL;
        END $$;
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_match_teams_exactly_two
        AFTER INSERT OR UPDATE OR DELETE ON match_teams
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION krikbuzz_assert_match_teams_valid();
        """
    )

    # Immutability of the participating teams after creation: without this,
    # updating matches.team_a/team_b could desynchronise the columns from the
    # already validated match_teams rows.
    op.execute(
        """
        CREATE FUNCTION krikbuzz_assert_match_teams_stable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.team_a_id IS DISTINCT FROM NEW.team_a_id
               OR OLD.team_b_id IS DISTINCT FROM NEW.team_b_id THEN
                RAISE EXCEPTION
                    'participating teams of match % are immutable after creation',
                    NEW.id;
            END IF;
            RETURN NEW;
        END $$;
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_matches_teams_immutable
        AFTER UPDATE ON matches
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION krikbuzz_assert_match_teams_stable();
        """
    )

    # ------------------------------------------------------------------
    # 7. SOFT DELETE ONLY enforcement: reject any physical DELETE of a
    #    match row, including child-less matches. The supported operation is
    #    UPDATE matches SET deleted_at = now().
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE FUNCTION krikbuzz_forbid_match_deletion()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION
                'Physical deletion of matches is prohibited; soft-delete instead '
                'with UPDATE matches SET deleted_at';
        END $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_matches_no_hard_delete
        BEFORE DELETE ON matches
        FOR EACH ROW EXECUTE FUNCTION krikbuzz_forbid_match_deletion();
        """
    )


def downgrade() -> None:
    """DESTRUCTIVE: removes triggers/functions and drops the initial schema.

    Never run this against a database whose data is needed; it deletes every
    Phase 2 table (users, teams, players, matches, match_teams,
    match_players, innings, balls, predictions, chat_messages).
    """
    # Triggers/functions first, then tables in reverse dependency order.
    op.execute("DROP TRIGGER IF EXISTS trg_matches_no_hard_delete ON matches;")
    op.execute("DROP FUNCTION IF EXISTS krikbuzz_forbid_match_deletion();")
    op.execute("DROP TRIGGER IF EXISTS trg_matches_teams_immutable ON matches;")
    op.execute("DROP FUNCTION IF EXISTS krikbuzz_assert_match_teams_stable();")
    op.execute("DROP TRIGGER IF EXISTS trg_match_teams_exactly_two ON match_teams;")
    op.execute("DROP FUNCTION IF EXISTS krikbuzz_assert_match_teams_valid();")

    op.drop_index("ix_balls_innings_over", table_name="balls")
    op.drop_index("ix_balls_bowler", table_name="balls")
    op.drop_index("ix_balls_batter", table_name="balls")
    op.drop_table("balls")

    op.drop_index("ix_predictions_scoring", table_name="predictions")
    op.drop_index("ix_predictions_user", table_name="predictions")
    op.drop_table("predictions")

    op.drop_index("ix_chat_user", table_name="chat_messages")
    op.drop_index("ix_chat_feed", table_name="chat_messages")
    op.drop_table("chat_messages")

    op.drop_table("match_players")
    op.drop_table("innings")
    # matches references match_teams; drop matches before match_teams, and
    # teams only after every referencing table is gone.
    op.drop_index("ix_matches_live", table_name="matches")
    op.drop_index("ix_matches_start_at", table_name="matches")
    op.drop_table("matches")
    op.drop_table("match_teams")
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_table("users")
    op.drop_table("players")
    op.drop_table("teams")
