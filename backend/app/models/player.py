"""Player and MatchPlayer models.

Player is global reference data (one row per real player, owned by a team).
MatchPlayer is the per-match squad row; its composite unique key
(match_id, player_id) is the target referenced by every player column on
balls, which is how the schema proves that a batter/non-striker/bowler was
part of that match's squad.

Composite anchors:
- (team_id, id) unique on players lets match_players carry
  (team_id, player_id) -> players(team_id, id), proving the squad row's team
  equals the player's registered team.
- (match_id, team_id) -> match_teams(match_id, team_id) proves the squad row's
  team participates in that match.

Squad rows are historical data: matches are soft-deleted only and squad rows
are never physically removed, so all match-owned foreign keys are RESTRICT.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Player(Base):
    __tablename__ = "players"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str | None] = mapped_column(String(20))
    batting_style: Mapped[str | None] = mapped_column(String(30))
    bowling_style: Mapped[str | None] = mapped_column(String(30))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    team: Mapped["Team"] = relationship("Team", back_populates="players")

    __table_args__ = (
        ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            ondelete="RESTRICT",
            name="fk_players_team",
        ),
        UniqueConstraint("team_id", "name", name="uq_players_team_name"),
        # Anchor for match_players(team_id, player_id) composite FK.
        UniqueConstraint("team_id", "id", name="uq_players_team_id_id"),
        CheckConstraint(
            "role IS NULL OR role IN ('batter', 'bowler', 'all_rounder', 'wicket_keeper')",
            name="players_role_values",
        ),
    )


class MatchPlayer(Base):
    __tablename__ = "match_players"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    match_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    player_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    role_in_match: Mapped[str | None] = mapped_column(String(20))
    is_captain: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    is_wicket_keeper: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            ondelete="RESTRICT",
            name="fk_match_players_match",
        ),
        ForeignKeyConstraint(
            ["player_id"],
            ["players.id"],
            ondelete="RESTRICT",
            name="fk_match_players_player",
        ),
        ForeignKeyConstraint(
            ["match_id", "team_id"],
            ["match_teams.match_id", "match_teams.team_id"],
            ondelete="RESTRICT",
            name="fk_match_players_match_team",
        ),
        ForeignKeyConstraint(
            ["team_id", "player_id"],
            ["players.team_id", "players.id"],
            ondelete="RESTRICT",
            name="fk_match_players_player_team",
        ),
        UniqueConstraint("match_id", "player_id", name="uq_match_players_squad"),
    )
