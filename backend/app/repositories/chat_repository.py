"""ChatMessage persistence queries (reuses existing chat_messages table)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ChatMessage, User


class ChatRepository:
    """Read/write access to approved fan chat messages."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(
        self,
        *,
        user_id: int,
        match_id: int,
        content: str,
    ) -> ChatMessage:
        """Stage an approved chat message and flush; never commits."""
        message = ChatMessage(
            user_id=user_id,
            match_id=match_id,
            content=content,
            moderation_status="approved",
        )
        self._session.add(message)
        self._session.flush()
        self._session.refresh(message)
        return message

    def list_approved(
        self,
        match_id: int,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[tuple[ChatMessage, str]], int]:
        """Return (message, user_display_name) pairs in stable newest-first order."""
        total = (
            self._session.scalar(
                select(func.count())
                .select_from(ChatMessage)
                .where(
                    ChatMessage.match_id == match_id,
                    ChatMessage.moderation_status == "approved",
                )
            )
            or 0
        )
        if total == 0:
            return [], 0

        stmt = (
            select(ChatMessage, User.display_name)
            .join(User, ChatMessage.user_id == User.id)
            .where(
                ChatMessage.match_id == match_id,
                ChatMessage.moderation_status == "approved",
            )
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = self._session.execute(stmt).all()
        return [(msg, str(display_name)) for msg, display_name in rows], int(total)
