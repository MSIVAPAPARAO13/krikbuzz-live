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

from pydantic import BaseModel, Field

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
    """Envelope for GET /api/matches payloads (list plus pagination meta)."""

    matches: list[MatchPublic]
