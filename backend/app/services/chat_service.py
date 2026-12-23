"""Real-time fan chat service and Redis atomic sliding-window rate limiter."""

from __future__ import annotations

import logging
import math
import time
import uuid
from typing import Any, Awaitable, Callable, Optional

import redis.asyncio as aioredis
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.repositories import ChatRepository, MatchRepository
from app.schemas.chat import ChatHistoryResponse, ChatMessagePublic
from app.schemas.common import PaginationMeta
from app.services.chat_moderation_service import ChatModerationService
from app.services.errors import (
    ChatModerationBlockedError,
    NotFoundError,
    RateLimitExceededError,
    ServiceUnavailableError,
)

logger = logging.getLogger(__name__)

MAX_CHAT_PAGE_SIZE = 100
DEFAULT_CHAT_PAGE_SIZE = 50

# Atomic sliding-window rate limit Lua script.
# KEYS[1] = rate limit key (per user)
# ARGV[1] = now_ms
# ARGV[2] = window_ms
# ARGV[3] = max_messages
# ARGV[4] = unique member id
# Returns {1, 0} if allowed, or {0, retry_after_seconds} if rate-limited.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local max_messages = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff = now_ms - window_ms

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)
if count >= max_messages then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if #oldest >= 2 then
        retry_ms = (tonumber(oldest[2]) + window_ms) - now_ms
        if retry_ms < 1000 then
            retry_ms = 1000
        end
    end
    local retry_sec = math.ceil(retry_ms / 1000)
    return {0, retry_sec}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)
return {1, 0}
"""


class RedisChatRateLimiter:
    """Distributed atomic Redis sliding-window rate limiter for fan chat."""

    def __init__(
        self,
        redis_client_provider: Callable[[], aioredis.Redis],
        *,
        max_messages: int = 5,
        window_seconds: int = 10,
        key_prefix: str = "krikbuzz:ratelimit:chat",
    ) -> None:
        self._get_redis = redis_client_provider
        self._max_messages = max_messages
        self._window_ms = window_seconds * 1000
        self._key_prefix = key_prefix

    async def check_and_consume(self, subject: int | str) -> None:
        """Atomically enforce the per-subject limit; fail closed (503) if Redis is down."""
        subject_key = f"user:{subject}" if isinstance(subject, int) else str(subject)
        key = f"{self._key_prefix}:{subject_key}"
        now_ms = int(time.time() * 1000)
        member = f"{now_ms}:{uuid.uuid4().hex}"
        try:
            client = self._get_redis()
            result = await client.eval(
                _SLIDING_WINDOW_LUA,
                1,
                key,
                str(now_ms),
                str(self._window_ms),
                str(self._max_messages),
                member,
            )
            allowed = int(result[0])
            retry_after = int(result[1]) if len(result) > 1 else 1
        except Exception as exc:
            logger.warning(
                "Chat rate-limit Redis check failed (%s).", type(exc).__name__
            )
            raise ServiceUnavailableError(
                "rate limiting service temporarily unavailable"
            ) from exc

        if allowed == 0:
            raise RateLimitExceededError(max(1, retry_after))


class ChatService:
    """Coordinates rate limiting, AI moderation, persistence, and Redis broadcast."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        rate_limiter: RedisChatRateLimiter,
        moderation_service: ChatModerationService,
        publisher: Optional[Callable[[str, dict[str, Any]], Awaitable[bool]]] = None,
    ) -> None:
        self._session_factory = session_factory
        self._rate_limiter = rate_limiter
        self._moderation = moderation_service
        self._publisher = publisher

    def _validate_active_match_sync(self, external_code: str) -> int:
        session = self._session_factory()
        try:
            match = MatchRepository(session).get_by_external_code(external_code)
            if match is None:
                raise NotFoundError("match", external_code)
            if match.status in {"completed", "abandoned"}:
                raise ValueError("match is not active for chat")
            return match.id
        finally:
            session.close()

    def _persist_approved_message_sync(
        self,
        *,
        match_id: int,
        user_id: int,
        content: str,
    ):
        session = self._session_factory()
        try:
            msg = ChatRepository(session).create(
                user_id=user_id,
                match_id=match_id,
                content=content,
            )
            session.commit()
            return msg
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _get_history_sync(
        self,
        external_code: str,
        *,
        limit: int,
        offset: int,
    ) -> ChatHistoryResponse:
        session = self._session_factory()
        try:
            match = MatchRepository(session).get_by_external_code(external_code)
            if match is None:
                raise NotFoundError("match", external_code)
            rows, total = ChatRepository(session).list_approved(
                match.id, limit=limit, offset=offset
            )
            messages = [
                ChatMessagePublic(
                    message_id=msg.id,
                    match_id=external_code,
                    user=display_name,
                    text=msg.content,
                    created_at=msg.created_at,
                )
                for msg, display_name in rows
            ]
            return ChatHistoryResponse(
                messages=messages,
                meta=PaginationMeta(
                    page=offset // limit + 1,
                    page_size=limit,
                    total=total,
                ),
            )
        finally:
            session.close()

    async def send_message(
        self,
        *,
        external_code: str,
        user_id: int,
        display_name: str,
        text: str,
    ) -> ChatMessagePublic:
        """Rate-limit -> moderate -> persist -> commit -> publish chat message."""
        # 1. Validate match existence & active status.
        match_id = await run_in_threadpool(
            self._validate_active_match_sync, external_code
        )

        # 2. Enforce Redis atomic rate limit (5 messages / 10s).
        await self._rate_limiter.check_and_consume(user_id)

        # 3. Synchronous AI moderation (fail closed on provider failure; 422 on block).
        decision = await self._moderation.moderate(text)
        if decision.status == "blocked":
            raise ChatModerationBlockedError(
                decision.reason or "message rejected by moderation"
            )

        # 4. Persist approved message and commit.
        saved = await run_in_threadpool(
            self._persist_approved_message_sync,
            match_id=match_id,
            user_id=user_id,
            content=text,
        )

        # 5. Broadcast over Redis Pub/Sub after commit (failure never rolls back DB).
        if self._publisher is not None:
            ws_payload = {
                "type": "chat_message",
                "match_id": external_code,
                "message": {
                    "id": saved.id,
                    "user_id": user_id,
                    "display_name": display_name,
                    "text": saved.content,
                    "created_at": saved.created_at.isoformat(),
                },
            }
            try:
                await self._publisher(external_code, ws_payload)
            except Exception as exc:
                logger.warning(
                    "Chat WebSocket broadcast failed for match '%s' (%s).",
                    external_code,
                    type(exc).__name__,
                )

        return ChatMessagePublic(
            message_id=saved.id,
            match_id=external_code,
            user=display_name,
            text=saved.content,
            created_at=saved.created_at,
        )

    async def get_history(
        self,
        external_code: str,
        *,
        limit: int = DEFAULT_CHAT_PAGE_SIZE,
        offset: int = 0,
    ) -> ChatHistoryResponse:
        if not isinstance(limit, int) or limit < 1 or limit > MAX_CHAT_PAGE_SIZE:
            raise ValueError("chat limit must be between 1 and 100")
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("chat offset must be zero or greater")
        return await run_in_threadpool(
            self._get_history_sync,
            external_code,
            limit=limit,
            offset=offset,
        )


def build_chat_service(
    session_factory: sessionmaker[Session],
    redis_client_provider: Callable[[], aioredis.Redis],
    *,
    publisher: Optional[Callable[[str, dict[str, Any]], Awaitable[bool]]] = None,
    moderation_service: Optional[ChatModerationService] = None,
    settings: Optional[Settings] = None,
) -> ChatService:
    cfg = settings or get_settings()
    rate_limiter = RedisChatRateLimiter(
        redis_client_provider,
        max_messages=cfg.chat_rate_limit_max_messages,
        window_seconds=cfg.chat_rate_limit_window_seconds,
    )
    mod = moderation_service or ChatModerationService(settings=cfg)
    return ChatService(
        session_factory=session_factory,
        rate_limiter=rate_limiter,
        moderation_service=mod,
        publisher=publisher,
    )
