"""Innings management endpoints (admin create, public read)."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_current_admin, get_innings_service
from app.core.config import get_settings
from app.models import User
from app.schemas.innings import InningsCreate, InningsListResponse, InningsPublic
from app.schemas.team import TeamPublic
from app.services.errors import DuplicateInningsError, NotFoundError
from app.services.innings_service import InningsResult, InningsService

settings = get_settings()

admin_router = APIRouter(
    prefix=f"{settings.api_prefix}/admin/matches/{{match_id}}/innings",
    tags=["admin-innings"],
)
public_router = APIRouter(
    prefix=f"{settings.api_prefix}/matches/{{match_id}}/innings",
    tags=["innings"],
)


def _innings_public(result: InningsResult) -> InningsPublic:
    return InningsPublic(
        innings=result.innings.innings_no,
        batting_team=TeamPublic.model_validate(result.teams[result.innings.batting_team_id]),
        bowling_team=TeamPublic.model_validate(result.teams[result.innings.bowling_team_id]),
        target_runs=result.innings.target_runs,
        status=result.innings.status,
    )


@admin_router.post("", response_model=InningsPublic, status_code=status.HTTP_201_CREATED)
def create_innings(
    match_id: int,
    payload: InningsCreate,
    service: InningsService = Depends(get_innings_service),
    current_user: User = Depends(get_current_admin),
) -> InningsPublic:
    try:
        result = service.create_innings(
            match_id=match_id,
            batting_team_id=payload.batting_team_id,
            bowling_team_id=payload.bowling_team_id,
            target_runs=payload.target_runs,
        )
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    except DuplicateInningsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    return _innings_public(result)


@public_router.get("", response_model=InningsListResponse)
def list_innings(
    match_id: int,
    service: InningsService = Depends(get_innings_service),
) -> InningsListResponse:
    try:
        listing = service.list_innings(match_id)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    return InningsListResponse(
        innings=[
            InningsPublic(
                innings=item.innings_no,
                batting_team=TeamPublic.model_validate(listing.teams[item.batting_team_id]),
                bowling_team=TeamPublic.model_validate(listing.teams[item.bowling_team_id]),
                target_runs=item.target_runs,
                status=item.status,
            )
            for item in listing.items
        ]
    )


@public_router.get("/{innings_id}", response_model=InningsPublic)
def get_innings(
    match_id: int,
    innings_id: int,
    service: InningsService = Depends(get_innings_service),
) -> InningsPublic:
    try:
        result = service.get_innings(match_id, innings_id)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    return _innings_public(result)
