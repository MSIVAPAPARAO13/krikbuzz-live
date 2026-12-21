"""User model.

Signup contract fields only: email + password + name (stored as
display_name). No client-facing username. Role is server-assigned and always
defaults to 'fan'; admin provisioning is an operator concern, never a public
signup input. Email uniqueness is enforced case-insensitively by a unique
functional index on lower(email); the service layer still lowercases writes
so the stored value is canonical.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )

    email: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(50))
    role: Mapped[str] = mapped_column(
        String(10), server_default=text("'fan'"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, server_default=text("true"), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    predictions: Mapped[list["Prediction"]] = relationship(
        "Prediction", back_populates="user", passive_deletes=True
    )
    chat_messages: Mapped[list["ChatMessage"]] = relationship(
        "ChatMessage", back_populates="user", passive_deletes=True
    )

    __table_args__ = (
        # Case-insensitive uniqueness (database safety net on top of
        # service-side lowercase normalisation).
        Index(
            "uq_users_email_lower",
            text("lower(email)"),
            unique=True,
        ),
        CheckConstraint(
            "email ~ '^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$'",
            name="users_email_format",
        ),
        CheckConstraint(
            "role IN ('fan', 'admin')", name="users_role_values"
        ),
    )
