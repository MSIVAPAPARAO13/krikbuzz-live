"""Ball model: the per-match event log.

Every row is either a delivery (is_delivery = true) or a standalone penalty
event (is_delivery = false). Delivery counting concepts that must stay
distinct:

- sequence_no: unique increasing event number within the match; drives
  ball-by-ball replay and `since`-based reconnection. Allocated under the
  match row lock from matches.ball_sequence_counter.
- delivery_number_in_over: ordinal of this delivery ATTEMPT within its over,
  counting wides and no-balls. It is a positioning key (unique with
  innings/over), never a legal-ball tally; displayed overs are computed only
  from COUNT(*) FILTER (WHERE is_legal).
- is_legal: generated; whether this row consumes one of the over's six legal
  balls (false for wides, no-balls and every standalone penalty event).
- batter_faced: generated; whether the striker is credited with facing the
  delivery (a no-ball counts, a wide does not; byes/leg-byes on legal
  deliveries count).

Generated scoring fields:
- total_runs: batter runs plus every extras bucket, penalties included.
- dismissed: true for every wicket_type except 'retired_hurt', so retired hurt
  never increases wickets fallen while retired out does.

Standalone penalty events carry scoring_team_id (one of the match's two
teams, anchored by composite FK to match_teams) and only extras_penalty; they
never carry participants, ordinals, bat runs or wickets, and they never touch
legal-ball counts, balls faced or bowler overs. Penalty runs are counted once:
batting-side penalties (scoring_team_id = innings.batting_team_id) belong to
the innings score; fielding-side penalties (scoring_team_id =
innings.bowling_team_id) are a separate credit to the fielding team.

Ball rows are immutable history attached to a soft-deleted-or-active match.
Matches are soft-deleted only (`deleted_at` on matches); balls are never
physically removed and sequence numbers never change, so replay and
reconnection survive soft deletion untouched.

Migration-level work intentionally NOT implemented here: the deferred
match_teams cardinality/membership trigger. No deletion-related trigger
behavior is required, because matches are soft-deleted only and child rows are
never physically removed. This module contains no Python substitute; those
objects must be created by the Alembic revision.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

WICKET_TYPE_VALUES = (
    "'bowled', 'caught', 'caught_behind', 'lbw', 'run_out', 'stumped', "
    "'hit_wicket', 'retired_hurt', 'retired_out', 'obstructing_the_field'"
)


class Ball(Base):
    __tablename__ = "balls"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    match_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    innings_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sequence_no: Mapped[int] = mapped_column(BigInteger, nullable=False)
    over_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # Attempted-delivery ordinal within the over (wides and no-balls
    # included); NOT a legal-ball tally. NULL on standalone penalty events.
    delivery_number_in_over: Mapped[int | None] = mapped_column(SmallInteger)
    is_delivery: Mapped[bool] = mapped_column(
        Boolean, server_default=text("true"), nullable=False
    )

    batter_id: Mapped[int | None] = mapped_column(BigInteger)
    non_striker_id: Mapped[int | None] = mapped_column(BigInteger)
    bowler_id: Mapped[int | None] = mapped_column(BigInteger)

    runs_batter: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("0"), nullable=False
    )
    extras_wides: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("0"), nullable=False
    )
    extras_noballs: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("0"), nullable=False
    )
    extras_byes: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("0"), nullable=False
    )
    extras_leg_byes: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("0"), nullable=False
    )
    extras_penalty: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("0"), nullable=False
    )
    scoring_team_id: Mapped[int | None] = mapped_column(BigInteger)

    # Generated scoring columns (stored, PostgreSQL-computed).
    is_legal: Mapped[bool] = mapped_column(
        Boolean,
        Computed(
            "is_delivery AND extras_wides = 0 AND extras_noballs = 0",
            persisted=True,
        ),
    )
    batter_faced: Mapped[bool] = mapped_column(
        Boolean,
        Computed("is_delivery AND extras_wides = 0", persisted=True),
    )
    total_runs: Mapped[int] = mapped_column(
        SmallInteger,
        Computed(
            "runs_batter + extras_wides + extras_noballs + extras_byes "
            "+ extras_leg_byes + extras_penalty",
            persisted=True,
        ),
    )

    wicket_type: Mapped[str | None] = mapped_column(String(20))
    player_out_id: Mapped[int | None] = mapped_column(BigInteger)
    fielder_id: Mapped[int | None] = mapped_column(BigInteger)
    dismissed: Mapped[bool] = mapped_column(
        Boolean,
        Computed(
            "wicket_type IS NOT NULL AND wicket_type <> 'retired_hurt'",
            persisted=True,
        ),
    )
    commentary: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            ondelete="RESTRICT",
            name="fk_balls_match",
        ),
        ForeignKeyConstraint(
            ["innings_id", "match_id"],
            ["innings.id", "innings.match_id"],
            ondelete="RESTRICT",
            name="fk_balls_innings_match",
        ),
        ForeignKeyConstraint(
            ["match_id", "scoring_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            ondelete="RESTRICT",
            name="fk_balls_scoring_team_match_teams",
        ),
        ForeignKeyConstraint(
            ["match_id", "batter_id"],
            ["match_players.match_id", "match_players.player_id"],
            ondelete="RESTRICT",
            name="fk_balls_batter_match_players",
        ),
        ForeignKeyConstraint(
            ["match_id", "non_striker_id"],
            ["match_players.match_id", "match_players.player_id"],
            ondelete="RESTRICT",
            name="fk_balls_non_striker_match_players",
        ),
        ForeignKeyConstraint(
            ["match_id", "bowler_id"],
            ["match_players.match_id", "match_players.player_id"],
            ondelete="RESTRICT",
            name="fk_balls_bowler_match_players",
        ),
        ForeignKeyConstraint(
            ["match_id", "player_out_id"],
            ["match_players.match_id", "match_players.player_id"],
            ondelete="RESTRICT",
            name="fk_balls_player_out_match_players",
        ),
        ForeignKeyConstraint(
            ["match_id", "fielder_id"],
            ["match_players.match_id", "match_players.player_id"],
            ondelete="RESTRICT",
            name="fk_balls_fielder_match_players",
        ),
        UniqueConstraint(
            "match_id", "sequence_no", name="uq_balls_match_sequence"
        ),
        UniqueConstraint(
            "innings_id",
            "over_number",
            "delivery_number_in_over",
            name="uq_balls_delivery_position",
        ),
        CheckConstraint(
            "sequence_no > 0 AND over_number > 0 "
            "AND (delivery_number_in_over IS NULL OR delivery_number_in_over > 0)",
            name="balls_positioning_positive",
        ),
        CheckConstraint(
            "runs_batter >= 0 AND extras_wides >= 0 AND extras_noballs >= 0 "
            "AND extras_byes >= 0 AND extras_leg_byes >= 0 AND extras_penalty >= 0",
            name="balls_runs_nonnegative",
        ),
        CheckConstraint(
            "extras_wides = 0 OR (runs_batter = 0 AND extras_noballs = 0)",
            name="balls_wide_excludes_bat_runs",
        ),
        CheckConstraint(
            "extras_byes = 0 OR extras_leg_byes = 0",
            name="balls_bye_classes_exclusive",
        ),
        CheckConstraint(
            "(wicket_type IS NULL) = (player_out_id IS NULL)",
            name="balls_wicket_presence",
        ),
        CheckConstraint(
            "player_out_id IS NULL OR player_out_id = batter_id "
            "OR player_out_id = non_striker_id",
            name="balls_player_out_is_participant",
        ),
        CheckConstraint(
            "wicket_type NOT IN ('bowled', 'caught', 'caught_behind', 'lbw', "
            "'stumped', 'hit_wicket') OR player_out_id = batter_id",
            name="balls_striker_side_dismissal",
        ),
        CheckConstraint(
            "wicket_type NOT IN ('caught', 'caught_behind', 'stumped', 'run_out') "
            "OR fielder_id IS NOT NULL",
            name="balls_fielder_required",
        ),
        CheckConstraint(
            "wicket_type NOT IN ('bowled', 'lbw', 'hit_wicket', 'retired_hurt', "
            "'retired_out') OR fielder_id IS NULL",
            name="balls_fielder_forbidden",
        ),
        CheckConstraint(
            "wicket_type IS NULL OR is_delivery",
            name="balls_wicket_requires_delivery",
        ),
        CheckConstraint(
            "(batter_id IS NULL AND non_striker_id IS NULL) "
            "OR batter_id IS DISTINCT FROM non_striker_id",
            name="balls_batters_distinct",
        ),
        CheckConstraint(
            "(batter_id IS NULL AND non_striker_id IS NULL AND bowler_id IS NULL) "
            "OR (bowler_id IS DISTINCT FROM batter_id "
            "AND bowler_id IS DISTINCT FROM non_striker_id)",
            name="balls_bowler_distinct_from_batters",
        ),
        CheckConstraint(
            f"wicket_type IS NULL OR wicket_type IN ({WICKET_TYPE_VALUES})",
            name="balls_wicket_type_values",
        ),
        # Exhaustive two-state shape: delivery vs standalone penalty event.
        CheckConstraint(
            "("
            "is_delivery "
            "AND batter_id IS NOT NULL "
            "AND non_striker_id IS NOT NULL "
            "AND bowler_id IS NOT NULL "
            "AND delivery_number_in_over IS NOT NULL "
            "AND scoring_team_id IS NULL "
            "AND extras_penalty = 0 "
            ") OR ("
            "NOT is_delivery "
            "AND batter_id IS NULL "
            "AND non_striker_id IS NULL "
            "AND bowler_id IS NULL "
            "AND delivery_number_in_over IS NULL "
            "AND scoring_team_id IS NOT NULL "
            "AND extras_penalty > 0 "
            "AND extras_wides = 0 "
            "AND extras_noballs = 0 "
            "AND extras_byes = 0 "
            "AND extras_leg_byes = 0 "
            "AND runs_batter = 0 "
            "AND wicket_type IS NULL "
            ")",
            name="balls_event_state",
        ),
        Index("ix_balls_innings_over", "innings_id", "over_number"),
        Index("ix_balls_batter", "batter_id"),
        Index("ix_balls_bowler", "bowler_id"),
    )
