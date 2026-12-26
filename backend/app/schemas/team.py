"""Safe team representations plus the admin creation request contract."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ORMModel


class TeamPublic(ORMModel):
    """Team reference used by match, innings and scoreboard payloads."""

    id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=100)
    short_name: str = Field(min_length=1, max_length=10)


class TeamCreate(BaseModel):
    """Admin request body for creating a team (no router exists yet)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    short_name: str = Field(min_length=1, max_length=10)

    @field_validator("name", "short_name")
    @classmethod
    def _trim_reference_value(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("value must not be empty or whitespace-only")
        return trimmed


class TeamListResponse(ORMModel):
    """Envelope for admin team directory."""

    teams: list[TeamPublic]
    total: int = Field(ge=0)

