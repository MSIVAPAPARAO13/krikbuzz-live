"""Safe team representations."""

from pydantic import Field

from app.schemas.common import ORMModel


class TeamPublic(ORMModel):
    """Team reference used by match, innings and scoreboard payloads."""

    id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=100)
    short_name: str = Field(min_length=1, max_length=10)
