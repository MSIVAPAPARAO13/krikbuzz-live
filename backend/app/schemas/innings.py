"""Innings response contracts.

Innings are identified publicly by their number within the match (1..4),
which is also the value the prediction request carries as ``innings``.
Team fields are populated by future services from participation joins.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.team import TeamPublic

InningsStatus = Literal["in_progress", "completed"]


class InningsPublic(BaseModel):
    """Innings details."""

    innings: int = Field(ge=1, le=4, description="innings number within the match")
    batting_team: TeamPublic
    bowling_team: TeamPublic
    target_runs: int | None = Field(default=None, gt=0)
    status: InningsStatus


class InningsCreate(BaseModel):
    """Admin request body for creating an innings.

    The bowling side may be omitted when the match has exactly two
    participants; innings numbers and identifiers are system-managed.
    """

    model_config = ConfigDict(extra="forbid")

    batting_team_id: int = Field(ge=1)
    bowling_team_id: int | None = Field(default=None, ge=1)
    target_runs: int | None = Field(default=None, gt=0)


class InningsListResponse(BaseModel):
    """Innings listing envelope for one match, innings-number ordered."""

    innings: list[InningsPublic]

