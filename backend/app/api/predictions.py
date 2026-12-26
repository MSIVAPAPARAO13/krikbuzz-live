"""Fan over-run prediction submission and public match leaderboard routes."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_current_fan, get_prediction_service
from app.core.config import get_settings
from app.models import User
from app.schemas.leaderboard import LeaderboardResponse
from app.schemas.prediction import (
    PredictionCreate,
    PredictionListResponse,
    PredictionPublic,
)
from app.services.errors import DuplicatePredictionError, NotFoundError
from app.services.prediction_service import PredictionService

settings = get_settings()

router = APIRouter(prefix=settings.api_prefix, tags=["predictions"])


@router.post(
    "/matches/{external_code}/predictions",
    response_model=PredictionPublic,
    status_code=status.HTTP_201_CREATED,
)
def submit_prediction(
    external_code: str,
    payload: PredictionCreate,
    service: PredictionService = Depends(get_prediction_service),
    current_user: User = Depends(get_current_fan),
) -> PredictionPublic:
    """Submit a fan's run-bucket prediction for the next eligible over."""
    try:
        return service.submit_prediction(
            user_id=current_user.id,
            external_code=external_code,
            innings_no=payload.innings,
            over_number=payload.over,
            bucket=payload.bucket,
        )
    except NotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found"
        ) from None
    except DuplicatePredictionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None


@router.get(
    "/matches/{external_code}/predictions",
    response_model=PredictionListResponse,
)
def get_my_predictions(
    external_code: str,
    service: PredictionService = Depends(get_prediction_service),
    current_user: User = Depends(get_current_fan),
) -> PredictionListResponse:
    """Return the authenticated fan's predictions for a match so reloads restore locked state."""
    try:
        return service.get_user_predictions(
            user_id=current_user.id,
            external_code=external_code,
        )
    except NotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found"
        ) from None


@router.get(
    "/matches/{external_code}/leaderboard",
    response_model=LeaderboardResponse,
)
def get_leaderboard(
    external_code: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: PredictionService = Depends(get_prediction_service),
) -> LeaderboardResponse:
    """Return the public ranked fan leaderboard for a match."""
    try:
        return service.get_leaderboard(external_code, limit=limit, offset=offset)
    except NotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found"
        ) from None
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None
