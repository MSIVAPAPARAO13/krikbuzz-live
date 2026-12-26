"""Match request/response contracts.

The public match identifier is the external code string (``external_code``,
including ``demo`` for the always-live demo match); internal BIGINT ids and
the soft-delete marker ``deleted_at`` are not exposed. Match payloads are
built by future services from the ORM rows plus participation joins, so
``from_attributes`` is intentionally not used here: the ORM ``Match.id`` is
an internal integer and must never leak as the public identifier.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ORMModel, PaginationMeta
from app.schemas.team import TeamPublic

MatchFormat = Literal["T10", "T20", "ODI", "TEST"]
MatchStatus = Literal["scheduled", "live", "completed", "abandoned"]
TossDecision = Literal["bat", "bowl"]


class MatchPublic(BaseModel):
    """Match details as served by future match endpoints."""

    id: str = Field(min_length=1, max_length=30, description="external code, e.g. 'demo'")
    format: MatchFormat
    status: MatchStatus
    team_a: TeamPublic
    team_b: TeamPublic
    venue: str | None = Field(default=None, max_length=120)
    start_at: datetime | None = None
    overs_limit: int = Field(ge=1)
    toss_winner: TeamPublic | None = None
    toss_decision: TossDecision | None = None
    winner: TeamPublic | None = None
    result_summary: str | None = Field(default=None, max_length=200)


class MatchListResponse(BaseModel):
    """Envelope for GET /api/matches payloads (matches plus pagination meta)."""

    matches: list[MatchPublic]
    meta: PaginationMeta


class AdminMatchPublic(MatchPublic):
    """Admin-only match payload pairing internal match_id with MatchPublic fields."""

    match_id: int = Field(ge=1)


class AdminMatchListResponse(BaseModel):
    """Envelope for GET /api/admin/matches payloads."""

    matches: list[AdminMatchPublic]
    meta: PaginationMeta


class MatchCreate(BaseModel):
    """Admin request body for creating a match.

    The public identifier is the external code; internal ids, the soft-delete
    marker and sequence counter are never accepted from clients.
    """

    model_config = ConfigDict(extra="forbid")

    external_code: str = Field(min_length=1, max_length=30)
    format: MatchFormat
    status: MatchStatus = "scheduled"
    team_a_id: int = Field(ge=1)
    team_b_id: int = Field(ge=1)
    overs_limit: int = Field(default=20, ge=1)
    venue: str | None = Field(default=None, max_length=120)
    start_at: datetime | None = None

    @field_validator("external_code")
    @classmethod
    def _trim_external_code(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("external code must not be empty or whitespace-only")
        return trimmed

    @field_validator("venue")
    @classmethod
    def _normalize_venue(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class MatchUpdate(BaseModel):
    """Admin PATCH body for permitted match-detail updates.

    Every field is optional: omitted fields stay unchanged, while an explicit
    null clears a nullable field. Immutable fields (internal id, external
    code, participating teams, sequence counter, soft-delete marker and
    timestamps) have no representation here and ``extra="forbid"`` rejects
    any attempt to supply them.
    """

    model_config = ConfigDict(extra="forbid")

    format: MatchFormat | None = None
    status: MatchStatus | None = None
    venue: str | None = Field(default=None, max_length=120)
    start_at: datetime | None = None
    overs_limit: int | None = Field(default=None, ge=1)
    toss_winner_id: int | None = Field(default=None, ge=1)
    toss_decision: TossDecision | None = None
    winner_id: int | None = Field(default=None, ge=1)
    result_summary: str | None = Field(default=None, max_length=200)

    @field_validator("venue", "result_summary")
    @classmethod
    def _normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None

