"""Safe player representations."""

from typing import Literal

from pydantic import Field

from app.schemas.common import ORMModel

PlayerRole = Literal["batter", "bowler", "all_rounder", "wicket_keeper"]


class PlayerPublic(ORMModel):
    """Player reference; styles and role are optional reference metadata."""

    id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=100)
    role: PlayerRole | None = None
    batting_style: str | None = Field(default=None, max_length=30)
    bowling_style: str | None = Field(default=None, max_length=30)
    team_id: int = Field(ge=1)
