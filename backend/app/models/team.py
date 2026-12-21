"""Team model: reference data for the clubs/countries that play matches."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Identity,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(100))
    short_name: Mapped[str] = mapped_column(String(10))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    players: Mapped[list["Player"]] = relationship(
        "Player", back_populates="team", passive_deletes=True
    )

    __table_args__ = (
        UniqueConstraint("name", name="uq_teams_name"),
        UniqueConstraint("short_name", name="uq_teams_short_name"),
    )
