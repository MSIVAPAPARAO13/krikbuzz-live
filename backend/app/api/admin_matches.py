"""Admin match management endpoints.

Transport responsibilities only: validate bodies with the admin Pydantic
schemas, authorize through the existing ``get_current_admin`` dependency
(database role is the sole authorization source; JWT role claims are never
trusted), delegate to MatchService for creation/retrieval/partial updates,
translate domain errors into HTTP responses with generic details, and reuse
the shared public MatchPublic payload assembler. No SQLAlchemy queries live
here; the service owns every transaction boundary.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import (
    get_current_admin,
    get_match_service,
    get_player_service,
    get_team_service,
)
from app.api.matches import build_match_public
from app.core.config import get_settings
from app.models import User
from app.schemas.match import (
    AdminMatchListResponse,
    AdminMatchPublic,
    MatchCreate,
    MatchPublic,
    MatchStatus,
    MatchUpdate,
)
from app.schemas.player import PlayerCreate, PlayerListResponse, PlayerPublic
from app.schemas.team import TeamCreate, TeamListResponse, TeamPublic
from app.services.errors import (
    DuplicateMatchError,
    DuplicatePlayerError,
    DuplicateTeamError,
    InvalidMatchTeamsError,
    NotFoundError,
)
from app.services.match_service import MatchService
from app.services.player_service import PlayerService
from app.services.team_service import TeamService

settings = get_settings()

router = APIRouter(prefix=f"{settings.api_prefix}/admin/matches", tags=["admin-matches"])
admin_ref_router = APIRouter(prefix=f"{settings.api_prefix}/admin", tags=["admin-reference"])

_NOT_FOUND_DETAILS = {
    "match": "match not found",
    "team": "team not found",
}


def _not_found(entity: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=_NOT_FOUND_DETAILS.get(entity, "requested resource not found"),
    )


def _payload(service: MatchService, match) -> MatchPublic:
    teams = service.participating_teams([match])
    return build_match_public(match, teams)


@router.get("", response_model=AdminMatchListResponse)
def list_admin_matches(
    status_filter: MatchStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: MatchService = Depends(get_match_service),
    current_user: User = Depends(get_current_admin),
) -> AdminMatchListResponse:
    """List active matches with internal match_id for admin management."""
    result = service.list_matches(limit=limit, offset=offset, status=status_filter)
    teams = service.participating_teams(result.items)
    items = [
        AdminMatchPublic(
            match_id=match.id,
            **build_match_public(match, teams).model_dump(),
        )
        for match in result.items
    ]
    return AdminMatchListResponse(
        matches=items,
        meta={
            "page": offset // limit + 1 if limit else 1,
            "page_size": limit,
            "total": result.total,
        },
    )


@router.post("", response_model=MatchPublic, status_code=status.HTTP_201_CREATED)
def create_match(
    payload: MatchCreate,
    service: MatchService = Depends(get_match_service),
    current_user: User = Depends(get_current_admin),
) -> MatchPublic:
    """Create a match with exactly two distinct, existing participating teams."""
    try:
        match = service.create_match(
            external_code=payload.external_code,
            match_format=payload.format,
            match_status=payload.status,
            team_a_id=payload.team_a_id,
            team_b_id=payload.team_b_id,
            overs_limit=payload.overs_limit,
            venue=payload.venue,
            start_at=payload.start_at,
        )
    except DuplicateMatchError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="a match with this external code already exists",
        ) from None
    except NotFoundError as exc:
        raise _not_found(exc.entity) from None
    except InvalidMatchTeamsError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None
    return _payload(service, match)


@router.get("/{match_id}", response_model=MatchPublic)
def get_match(
    match_id: int,
    service: MatchService = Depends(get_match_service),
    current_user: User = Depends(get_current_admin),
) -> MatchPublic:
    """Return active match details; soft-deleted matches follow the 404 policy."""
    try:
        match = service.get_match(match_id)
    except NotFoundError:
        raise _not_found("match") from None
    return _payload(service, match)


@router.patch("/{match_id}", response_model=MatchPublic)
def update_match(
    match_id: int,
    payload: MatchUpdate,
    service: MatchService = Depends(get_match_service),
    current_user: User = Depends(get_current_admin),
) -> MatchPublic:
    """Partially update permitted match details; immutable fields are rejected."""
    try:
        match = service.update_match(
            match_id, payload.model_dump(exclude_unset=True)
        )
    except NotFoundError as exc:
        raise _not_found(exc.entity) from None
    except InvalidMatchTeamsError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from None
    return _payload(service, match)


@admin_ref_router.get("/teams", response_model=TeamListResponse)
def list_admin_teams(
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: TeamService = Depends(get_team_service),
    current_user: User = Depends(get_current_admin),
) -> TeamListResponse:
    """Return registered teams for admin match creation."""
    result = service.list_teams(limit=limit, offset=offset)
    return TeamListResponse(
        teams=[TeamPublic.model_validate(t) for t in result.items],
        total=result.total,
    )


@admin_ref_router.post(
    "/teams", response_model=TeamPublic, status_code=status.HTTP_201_CREATED
)
def create_admin_team(
    payload: TeamCreate,
    service: TeamService = Depends(get_team_service),
    current_user: User = Depends(get_current_admin),
) -> TeamPublic:
    """Create a registered cricket team."""
    try:
        team = service.create_team(name=payload.name, short_name=payload.short_name)
    except DuplicateTeamError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None
    return TeamPublic.model_validate(team)


@admin_ref_router.get("/players", response_model=PlayerListResponse)
def list_admin_players(
    team_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: PlayerService = Depends(get_player_service),
    current_user: User = Depends(get_current_admin),
) -> PlayerListResponse:
    """Return registered players (optionally filtered by team_id) for admin squads."""
    try:
        result = service.list_players(limit=limit, offset=offset, team_id=team_id)
    except NotFoundError as exc:
        raise _not_found(exc.entity) from None
    return PlayerListResponse(
        players=[PlayerPublic.model_validate(p) for p in result.items],
        total=result.total,
    )


@admin_ref_router.post(
    "/players", response_model=PlayerPublic, status_code=status.HTTP_201_CREATED
)
def create_admin_player(
    payload: PlayerCreate,
    service: PlayerService = Depends(get_player_service),
    current_user: User = Depends(get_current_admin),
) -> PlayerPublic:
    """Create a player belonging to an existing team."""
    try:
        player = service.create_player(
            team_id=payload.team_id,
            name=payload.name,
            role=payload.role,
            batting_style=payload.batting_style,
            bowling_style=payload.bowling_style,
        )
    except DuplicatePlayerError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except NotFoundError as exc:
        raise _not_found(exc.entity) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None
    return PlayerPublic.model_validate(player)
