"""Fan chat contracts.

Request body is exactly {"text": "..."} with 1..500 characters. Moderation
and Redis rate limiting are future service responsibilities; the response
schema exposes only approved-message fields (content is surfaced as ``text``
per the agreed payload shape).
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import PaginationMeta


class ChatMessageCreate(BaseModel):
    """POST chat body: {"text": "..."}."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    text: str = Field(min_length=1, max_length=500)


class ChatMessagePublic(BaseModel):
    """Approved chat message as broadcast or listed."""

    message_id: int = Field(ge=1)
    match_id: str | None = Field(default=None, min_length=1, max_length=30)
    user: str = Field(min_length=1, max_length=50, description="display name")
    text: str = Field(min_length=1, max_length=500)
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    """Paginated approved chat history for a match."""

    messages: list[ChatMessagePublic] = Field(default_factory=list)
    meta: PaginationMeta
