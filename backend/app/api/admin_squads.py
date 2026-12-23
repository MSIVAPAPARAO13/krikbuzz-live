"""Admin match-squad management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_current_admin, get_squad_service
from app.core.config import get_settings
from app.models import User
from app.schemas.squad import SquadMemberCreate, SquadMemberPublic, SquadMemberUpdate, SquadResponse
from app.services.errors import DuplicateSquadMemberError, InvalidSquadAssignmentError, NotFoundError, SquadLeadershipConflictError
from app.services.squad_service import SquadService, SquadMemberResult

settings = get_settings()
router = APIRouter(
    prefix=f"{settings.api_prefix}/admin/matches/{{match_id}}/squads",
    tags=["admin-squads"],
)


def _build_member_public(result: SquadMemberResult) -> SquadMemberPublic:
    from app.schemas.player import PlayerPublic
    from app.schemas.team import TeamPublic
    return SquadMemberPublic(
        match_id=result.member.match_id,
        player=PlayerPublic.model_validate(result.player),
        team=TeamPublic.model_validate(result.team),
        role_in_match=result.member.role_in_match,
        is_captain=result.member.is_captain,
        is_wicket_keeper=result.member.is_wicket_keeper,
    )


@router.post("", response_model=SquadMemberPublic, status_code=status.HTTP_201_CREATED)
def add_squad_member(
    match_id: int,
    payload: SquadMemberCreate,
    service: SquadService = Depends(get_squad_service),
    current_user: User = Depends(get_current_admin),
) -> SquadMemberPublic:
    try:
        result = service.add_squad_member(
            match_id=match_id,
            player_id=payload.player_id,
            team_id=payload.team_id,
            role_in_match=payload.role_in_match,
            is_captain=payload.is_captain,
            is_wicket_keeper=payload.is_wicket_keeper,
        )
    except DuplicateSquadMemberError:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(DuplicateSquadMemberError())) from None
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    except InvalidSquadAssignmentError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    except SquadLeadershipConflictError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    return _build_member_public(result)


@router.get("", response_model=SquadResponse)
def get_match_squad(
    match_id: int,
    service: SquadService = Depends(get_squad_service),
    current_user: User = Depends(get_current_admin),
) -> SquadResponse:
    try:
        snapshot = service.get_match_squad(match_id)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    from app.schemas.player import PlayerPublic
    from app.schemas.team import TeamPublic
    return SquadResponse(squad=[
        SquadMemberPublic(
            match_id=match_id,
            player=PlayerPublic.model_validate(snapshot.players[m.player_id]),
            team=TeamPublic.model_validate(snapshot.teams[m.team_id]),
            role_in_match=m.role_in_match,
            is_captain=m.is_captain,
            is_wicket_keeper=m.is_wicket_keeper,
        )
        for m in snapshot.members
    ])


@router.get("/{player_id}", response_model=SquadMemberPublic)
def get_squad_member(
    match_id: int,
    player_id: int,
    service: SquadService = Depends(get_squad_service),
    current_user: User = Depends(get_current_admin),
) -> SquadMemberPublic:
    try:
        result = service.get_squad_member(match_id, player_id)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    return _build_member_public(result)


@router.patch("/{player_id}", response_model=SquadMemberPublic)
def update_squad_member(
    match_id: int,
    player_id: int,
    payload: SquadMemberUpdate,
    service: SquadService = Depends(get_squad_service),
    current_user: User = Depends(get_current_admin),
) -> SquadMemberPublic:
    try:
        result = service.update_squad_member(
            match_id, player_id, payload.model_dump(exclude_unset=True)
        )
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    except (SquadLeadershipConflictError, InvalidSquadAssignmentError, ValueError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    return _build_member_public(result)
