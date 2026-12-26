"""Safe player representations plus the admin creation request contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class PlayerCreate(BaseModel):
    """Admin request body for creating a player (no router exists yet)."""

    model_config = ConfigDict(extra="forbid")

    team_id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=100)
    role: PlayerRole | None = None
    batting_style: str | None = Field(default=None, max_length=30)
    bowling_style: str | None = Field(default=None, max_length=30)

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("name must not be empty or whitespace-only")
        return trimmed

    @field_validator("batting_style", "bowling_style")
    @classmethod
    def _normalize_optional_style(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class PlayerListResponse(ORMModel):
    """Envelope for admin player directory."""

    players: list[PlayerPublic]
    total: int = Field(ge=0)

