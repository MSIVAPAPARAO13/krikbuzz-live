"""Public ball-history and scoreboard endpoints, plus admin simulate."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_current_admin, get_scoring_service
from app.core.config import get_settings
from app.models import User
from app.schemas.scoreboard import MatchScoreboard
from app.services.errors import NotFoundError
from app.services.scoring_service import ScoringService, ball_to_stream_event
from app.services.match_service import MatchService
from app.api.deps import get_match_service

settings = get_settings()

router = APIRouter(prefix=settings.api_prefix, tags=["scoring"])


def _resolve_match(external_code: str, match_service: MatchService):
    match = match_service.get_match_by_external_code(external_code)
    if match is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="match not found")
    return match


@router.get("/matches/{external_code}/balls")
def get_balls(
    external_code: str,
    since: int = Query(default=0, ge=0),
    match_service: MatchService = Depends(get_match_service),
    scoring_service: ScoringService = Depends(get_scoring_service),
):
    """Return all ball events for a match with sequence > since."""
    match = _resolve_match(external_code, match_service)
    balls, innings_no_map = scoring_service.get_balls_since(match.id, since)
    events = [
        ball_to_stream_event(ball, innings_no_map[ball.innings_id]).model_dump()
        for ball in balls
    ]
    return {"balls": events}


@router.get("/matches/{external_code}/scoreboard", response_model=MatchScoreboard)
def get_scoreboard(
    external_code: str,
    match_service: MatchService = Depends(get_match_service),
    scoring_service: ScoringService = Depends(get_scoring_service),
) -> MatchScoreboard:
    match = _resolve_match(external_code, match_service)
    return scoring_service.get_scoreboard(match.id, external_code)


@router.post("/matches/{external_code}/simulate", status_code=status.HTTP_201_CREATED)
def simulate_one(
    external_code: str,
    match_service: MatchService = Depends(get_match_service),
    scoring_service: ScoringService = Depends(get_scoring_service),
    current_user: User = Depends(get_current_admin),
):
    """Generate and persist one random valid delivery for the match."""
    match = _resolve_match(external_code, match_service)
    from app.services.simulator import generate_one_delivery

    try:
        result = generate_one_delivery(scoring_service, match.id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found") from None
    return {"sequence": result.ball.sequence_no, "over": result.ball.over_number}
