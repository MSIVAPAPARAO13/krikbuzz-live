"""Ask Match AI assistant endpoint with distributed Redis rate limiting."""

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import (
    get_ask_match_service,
    get_ask_rate_limiter,
    get_optional_current_user,
    resolve_client_ip,
)
from app.core.config import get_settings
from app.models import User
from app.schemas.ask import AskRequest, AskResponse
from app.services.ask_match_service import AskMatchService
from app.services.chat_service import RedisChatRateLimiter
from app.services.errors import (
    NotFoundError,
    RateLimitExceededError,
    ServiceUnavailableError,
)

settings = get_settings()

router = APIRouter(prefix=settings.api_prefix, tags=["ask-match"])


@router.post("/matches/{external_code}/ask", response_model=AskResponse)
async def ask_match(
    external_code: str,
    payload: AskRequest,
    request: Request,
    service: AskMatchService = Depends(get_ask_match_service),
    rate_limiter: RedisChatRateLimiter = Depends(get_ask_rate_limiter),
    current_user: User | None = Depends(get_optional_current_user),
) -> AskResponse:
    """Rate-limit and answer natural-language match questions using grounded DB facts."""
    if current_user is not None:
        subject = f"user:{current_user.id}"
    else:
        cfg = get_settings()
        subject = f"ip:{resolve_client_ip(request, cfg.trusted_proxy_ips)}"

    try:
        await rate_limiter.check_and_consume(subject)
        return await service.ask(
            external_code=external_code, question=payload.question
        )
    except RateLimitExceededError as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except NotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"{exc.entity} not found"
        ) from None
    except ServiceUnavailableError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from None
