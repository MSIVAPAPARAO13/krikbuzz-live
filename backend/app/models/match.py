"""Match and MatchTeam models.

MatchTeam holds exactly one row per participating team; the deferred
constraint trigger (migration-level work) enforces cardinality two and
membership equality with matches.team_a_id/team_b_id at commit time.

The four composite foreign keys (id, team_a_id / team_b_id /
toss_winner_team_id / winner_team_id) -> match_teams(match_id, team_id)
prove at the database level that the toss winner, match winner and innings
teams belong to this match. They are DEFERRABLE INITIALLY DEFERRED because a
match row cannot satisfy them until its two match_teams rows exist; match
creation inserts the match, then both match_teams rows, then commits.

Match deletion policy: SOFT DELETE ONLY.
- deleted_at is a timezone-aware nullable timestamp: NULL means the match is
  active; a timestamp means it has been soft-deleted.
- Physical deletion of match rows is prohibited; there is no hard-delete
  path here, no ON DELETE CASCADE on match-owned foreign keys, and the ORM
  session delete helper is never used for this operation.
- Service-level deletion behaviour (future implementation): retrieve the
  match, set deleted_at to the current UTC timestamp, commit; all related
  MatchTeam, MatchPlayer, Innings, Ball, Prediction and ChatMessage rows
  stay untouched and remain queryable for history.
- Active-match queries in future repositories/services must filter with
  `deleted_at IS NULL`; historical/admin queries may include soft-deleted
  matches explicitly.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class MatchTeam(Base):
    __tablename__ = "match_teams"

    match_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    team_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            ondelete="RESTRICT",
            name="fk_match_teams_match",
        ),
        ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            ondelete="RESTRICT",
            name="fk_match_teams_team",
        ),
    )


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    external_code: Mapped[str | None] = mapped_column(String(30))
    format: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), server_default=text("'scheduled'"), nullable=False
    )
    team_a_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    team_b_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    venue: Mapped[str | None] = mapped_column(String(120))
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    overs_limit: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("20"), nullable=False
    )
    toss_winner_team_id: Mapped[int | None] = mapped_column(BigInteger)
    toss_decision: Mapped[str | None] = mapped_column(String(4))
    winner_team_id: Mapped[int | None] = mapped_column(BigInteger)
    result_summary: Mapped[str | None] = mapped_column(String(200))
    ball_sequence_counter: Mapped[int] = mapped_column(
        BigInteger, server_default=text("0"), nullable=False
    )
    # Soft-delete marker: NULL = active match; timestamp = soft-deleted.
    # Physical deletion of match rows is prohibited (see module docstring).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    innings: Mapped[list["Innings"]] = relationship("Innings")
    # Collections reached through single-column match FKs; kept view-only so
    # ORM flushes never try to manage them. Matches are soft-deleted only, so
    # these are read paths, never delete paths.
    balls: Mapped[list["Ball"]] = relationship("Ball", viewonly=True)
    predictions: Mapped[list["Prediction"]] = relationship(
        "Prediction", viewonly=True
    )
    chat_messages: Mapped[list["ChatMessage"]] = relationship(
        "ChatMessage", viewonly=True
    )
    match_teams: Mapped[list[MatchTeam]] = relationship(
        MatchTeam,
        viewonly=True,
        primaryjoin="Match.id == foreign(MatchTeam.match_id)",
    )
    match_players: Mapped[list["MatchPlayer"]] = relationship(
        "MatchPlayer", viewonly=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["team_a_id"],
            ["teams.id"],
            ondelete="RESTRICT",
            name="fk_matches_team_a",
        ),
        ForeignKeyConstraint(
            ["team_b_id"],
            ["teams.id"],
            ondelete="RESTRICT",
            name="fk_matches_team_b",
        ),
        ForeignKeyConstraint(
            ["toss_winner_team_id"],
            ["teams.id"],
            ondelete="RESTRICT",
            name="fk_matches_toss_winner_team",
        ),
        ForeignKeyConstraint(
            ["winner_team_id"],
            ["teams.id"],
            ondelete="RESTRICT",
            name="fk_matches_winner_team",
        ),
        ForeignKeyConstraint(
            ["id", "team_a_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_matches_team_a_match_teams",
        ),
        ForeignKeyConstraint(
            ["id", "team_b_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_matches_team_b_match_teams",
        ),
        ForeignKeyConstraint(
            ["id", "toss_winner_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_matches_toss_winner_match_teams",
        ),
        ForeignKeyConstraint(
            ["id", "winner_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_matches_winner_match_teams",
        ),
        UniqueConstraint("external_code", name="uq_matches_external_code"),
        CheckConstraint(
            "format IN ('T10', 'T20', 'ODI', 'TEST')", name="matches_format_values"
        ),
        CheckConstraint(
            "status IN ('scheduled', 'live', 'completed', 'abandoned')",
            name="matches_status_values",
        ),
        CheckConstraint("overs_limit > 0", name="matches_overs_limit_positive"),
        CheckConstraint(
            "team_a_id <> team_b_id", name="matches_distinct_participants"
        ),
        CheckConstraint(
            "toss_decision IS NULL OR toss_decision IN ('bat', 'bowl')",
            name="matches_toss_decision_values",
        ),
        Index("ix_matches_start_at", "start_at"),
        Index(
            "ix_matches_live",
            "status",
            postgresql_where=text("status = 'live'"),
        ),
    )
