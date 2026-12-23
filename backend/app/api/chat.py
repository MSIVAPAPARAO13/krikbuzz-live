"""Real-time fan chat endpoints (fan-only POST, public paginated GET)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_chat_service, get_current_fan
from app.core.config import get_settings
from app.models import User
from app.schemas.chat import ChatHistoryResponse, ChatMessageCreate, ChatMessagePublic
from app.services.chat_service import ChatService
from app.services.errors import (
    ChatModerationBlockedError,
    NotFoundError,
    RateLimitExceededError,
    ServiceUnavailableError,
)

settings = get_settings()

router = APIRouter(prefix=settings.api_prefix, tags=["chat"])


@router.post(
    "/matches/{external_code}/chat",
    response_model=ChatMessagePublic,
    status_code=status.HTTP_201_CREATED,
)
async def post_chat_message(
    external_code: str,
    payload: ChatMessageCreate,
    service: ChatService = Depends(get_chat_service),
    current_user: User = Depends(get_current_fan),
) -> ChatMessagePublic:
    """Rate-limit, AI-moderate, persist, and broadcast a fan chat message."""
    try:
        return await service.send_message(
            external_code=external_code,
            user_id=current_user.id,
            display_name=current_user.display_name,
            text=payload.text,
        )
    except NotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found"
        ) from None
    except RateLimitExceededError as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except ServiceUnavailableError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    except (ChatModerationBlockedError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None


@router.get(
    "/matches/{external_code}/chat",
    response_model=ChatHistoryResponse,
)
async def get_chat_history(
    external_code: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: ChatService = Depends(get_chat_service),
) -> ChatHistoryResponse:
    """Return paginated approved fan chat messages for an active match."""
    try:
        return await service.get_history(external_code, limit=limit, offset=offset)
    except NotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found"
        ) from None
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None
