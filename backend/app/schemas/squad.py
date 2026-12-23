"""Squad request/response contracts.

Squad identity is (match, player); payloads expose the player and team as
safe nested public objects plus match-specific metadata. No password or
system-managed field is representable.
"""

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.player import PlayerPublic, PlayerRole
from app.schemas.team import TeamPublic


class SquadMemberCreate(BaseModel):
    """Admin request body for adding one player to a match squad."""

    model_config = ConfigDict(extra="forbid")

    player_id: int = Field(ge=1)
    team_id: int | None = Field(default=None, ge=1)
    role_in_match: PlayerRole | None = None
    is_captain: bool = False
    is_wicket_keeper: bool = False


class SquadMemberUpdate(BaseModel):
    """Admin PATCH body for permitted squad-attribute updates.

    Omitted fields stay unchanged; booleans are supplied explicitly (false
    clears a leadership flag). Identity fields are immutable and absent.
    """

    model_config = ConfigDict(extra="forbid")

    role_in_match: PlayerRole | None = None
    is_captain: bool | None = None
    is_wicket_keeper: bool | None = None

    @field_validator("role_in_match")
    @classmethod
    def _normalize_role(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class SquadMemberPublic(BaseModel):
    """Safe squad-member representation."""

    match_id: int = Field(ge=1)
    player: PlayerPublic
    team: TeamPublic
    role_in_match: PlayerRole | None = None
    is_captain: bool
    is_wicket_keeper: bool


class SquadResponse(BaseModel):
    """Squad listing envelope for one match (or one participating team)."""

    squad: list[SquadMemberPublic]
