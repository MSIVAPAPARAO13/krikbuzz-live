"""Public match listing endpoint.

Transport responsibilities only: validate query parameters with Pydantic
typing, delegate pagination/filtering to MatchService.list_matches, assemble
the public match payloads (external code as the public id, nested safe team
references) from the ORM result plus the service-provided participating-team
mapping, and return the explicit MatchListResponse envelope with pagination
metadata. No SQLAlchemy queries live in this router; no authentication is
required by the fixed public contract.
"""

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_match_service
from app.core.config import get_settings
from app.models import Match, Team
from app.schemas.match import MatchListResponse, MatchPublic, MatchStatus
from app.schemas.team import TeamPublic
from app.services.match_service import MatchService

settings = get_settings()

router = APIRouter(prefix=f"{settings.api_prefix}/matches", tags=["matches"])


def build_match_public(match: Match, teams: dict[int, Team]) -> MatchPublic:
    """Assemble the public payload for one ORM match row.

    The public identifier is the external code (e.g. 'demo'); internal ids,
    the soft-delete marker and the sequence counter are never exposed.
    Toss/winner references are nested as safe TeamPublic payloads whenever
    they are set, alongside the toss decision and result summary.
    """
    return MatchPublic(
        id=match.external_code,
        format=match.format,
        status=match.status,
        team_a=TeamPublic.model_validate(teams[match.team_a_id]),
        team_b=TeamPublic.model_validate(teams[match.team_b_id]),
        venue=match.venue,
        start_at=match.start_at,
        overs_limit=match.overs_limit,
        toss_winner=(
            TeamPublic.model_validate(teams[match.toss_winner_team_id])
            if match.toss_winner_team_id is not None
            else None
        ),
        toss_decision=match.toss_decision,
        winner=(
            TeamPublic.model_validate(teams[match.winner_team_id])
            if match.winner_team_id is not None
            else None
        ),
        result_summary=match.result_summary,
    )


@router.get("", response_model=MatchListResponse)
def list_matches(
    status: MatchStatus | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: MatchService = Depends(get_match_service),
) -> MatchListResponse:
    """Return active (non-soft-deleted) matches with filtering and paging."""
    result = service.list_matches(limit=limit, offset=offset, status=status)
    teams = service.participating_teams(result.items)
    return MatchListResponse(
        matches=[build_match_public(match, teams) for match in result.items],
        meta={
            "page": offset // limit + 1 if limit else 1,
            "page_size": limit,
            "total": result.total,
        },
    )
