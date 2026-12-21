"""Innings response contracts.

Innings are identified publicly by their number within the match (1..4),
which is also the value the prediction request carries as ``innings``.
Team fields are populated by future services from participation joins.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.team import TeamPublic

InningsStatus = Literal["in_progress", "completed"]


class InningsPublic(BaseModel):
    """Innings details."""

    innings: int = Field(ge=1, le=4, description="innings number within the match")
    batting_team: TeamPublic
    bowling_team: TeamPublic
    target_runs: int | None = Field(default=None, gt=0)
    status: InningsStatus
