"""ChatMessage model.

Lifecycle (service layer): Redis rate limit -> synchronous AI moderation ->
HTTP 422 for abusive content with nothing persisted or broadcast -> insert
with moderation_status='approved' -> broadcast only the committed approved
row. Provider unavailability fails closed (503, nothing stored, nothing
broadcast). Only 'approved' and 'rejected' exist as stored states, so a
pending/unmoderated message can never be read or broadcast.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    match_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    moderation_status: Mapped[str] = mapped_column(
        String(12), server_default=text("'approved'"), nullable=False
    )
    moderation_reason: Mapped[str | None] = mapped_column(String(200))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(
        "User", back_populates="chat_messages", passive_deletes=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_chat_messages_user",
        ),
        ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            ondelete="CASCADE",
            name="fk_chat_messages_match",
        ),
        CheckConstraint(
            "char_length(content) BETWEEN 1 AND 500",
            name="chat_messages_content_length",
        ),
        CheckConstraint(
            "moderation_status IN ('approved', 'rejected')",
            name="chat_messages_moderation_status_values",
        ),
        Index("ix_chat_feed", "match_id", "created_at"),
        Index("ix_chat_user", "user_id"),
    )
