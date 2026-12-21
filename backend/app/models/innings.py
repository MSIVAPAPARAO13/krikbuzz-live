"""Innings model.

Composite anchors:
- UNIQUE (id, match_id) lets balls and predictions reference
  (innings_id, match_id) -> innings(id, match_id), guaranteeing that a ball
  or prediction never points at another match's innings.
- Composite FKs (match_id, batting_team_id) and (match_id, bowling_team_id)
  -> match_teams prove both teams participate in this match.

Runs, wickets and overs are never stored here; they are derived from balls so
state cannot drift. Innings rows are historical data: matches are
soft-deleted only and innings are never physically removed, so the FK to
matches is RESTRICT like every other match-owned reference.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Innings(Base):
    __tablename__ = "innings"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    match_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    innings_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    batting_team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bowling_team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_runs: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(12), server_default=text("'in_progress'"), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            ondelete="RESTRICT",
            name="fk_innings_match",
        ),
        ForeignKeyConstraint(
            ["match_id", "batting_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            ondelete="RESTRICT",
            name="fk_innings_batting_team",
        ),
        ForeignKeyConstraint(
            ["match_id", "bowling_team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            ondelete="RESTRICT",
            name="fk_innings_bowling_team",
        ),
        UniqueConstraint("match_id", "innings_no", name="uq_innings_match_number"),
        # Anchor referenced by balls and predictions composite FKs.
        UniqueConstraint("id", "match_id", name="uq_innings_id_match"),
        CheckConstraint(
            "innings_no BETWEEN 1 AND 4", name="innings_number_range"
        ),
        CheckConstraint(
            "batting_team_id <> bowling_team_id",
            name="innings_distinct_teams",
        ),
        CheckConstraint(
            "target_runs IS NULL OR target_runs > 0",
            name="innings_target_runs_positive",
        ),
        CheckConstraint(
            "status IN ('in_progress', 'completed')",
            name="innings_status_values",
        ),
    )
