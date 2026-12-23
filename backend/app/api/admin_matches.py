"""Admin match management endpoints.

Transport responsibilities only: validate bodies with the admin Pydantic
schemas, authorize through the existing ``get_current_admin`` dependency
(database role is the sole authorization source; JWT role claims are never
trusted), delegate to MatchService for creation/retrieval/partial updates,
translate domain errors into HTTP responses with generic details, and reuse
the shared public MatchPublic payload assembler. No SQLAlchemy queries live
here; the service owns every transaction boundary.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_current_admin
from app.api.matches import build_match_public
from app.api.deps import get_match_service
from app.core.config import get_settings
from app.models import User
from app.schemas.match import MatchCreate, MatchPublic, MatchUpdate
from app.services.errors import (
    DuplicateMatchError,
    InvalidMatchTeamsError,
    NotFoundError,
)
from app.services.match_service import MatchService

settings = get_settings()

router = APIRouter(prefix=f"{settings.api_prefix}/admin/matches", tags=["admin-matches"])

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
