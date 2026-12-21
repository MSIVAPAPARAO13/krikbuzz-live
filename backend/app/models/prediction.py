"""Prediction model.

One prediction per user per innings and over is enforced by the unique key
(user_id, innings_id, over_number); innings -> match is foreign-key
guaranteed, so the key satisfies the business rule without carrying
match_id in the key (match_id stays for direct leaderboard scoping and for
the composite innings anchor FK).

Bucket encoding: 1 = 0-5 runs, 2 = 6-10 runs, 3 = 11+ runs. Scoring awards
10 points for the exact bucket, 3 for an adjacent bucket, 0 otherwise.

Concurrency contract (service layer implements it; the model stores the
outcome): submission and first-delivery insertion both take
SELECT ... FOR UPDATE on the same matches row; submission checks for an
existing delivery (is_delivery = true) in that innings and over, so
standalone penalty events never start an over; the first-delivery
transaction flips that over's open predictions to 'locked'.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    match_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    innings_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    over_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    bucket: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        String(10), server_default=text("'open'"), nullable=False
    )
    actual_bucket: Mapped[int | None] = mapped_column(SmallInteger)
    points_awarded: Mapped[int] = mapped_column(
        SmallInteger, server_default=text("0"), nullable=False
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(
        "User", back_populates="predictions", passive_deletes=True
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_predictions_user",
        ),
        ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            ondelete="CASCADE",
            name="fk_predictions_match",
        ),
        ForeignKeyConstraint(
            ["innings_id", "match_id"],
            ["innings.id", "innings.match_id"],
            ondelete="CASCADE",
            name="fk_predictions_innings_match",
        ),
        UniqueConstraint(
            "user_id",
            "innings_id",
            "over_number",
            name="uq_predictions_user_innings_over",
        ),
        CheckConstraint("over_number > 0", name="predictions_over_positive"),
        CheckConstraint("bucket IN (1, 2, 3)", name="predictions_bucket_values"),
        CheckConstraint(
            "actual_bucket IS NULL OR actual_bucket IN (1, 2, 3)",
            name="predictions_actual_bucket_values",
        ),
        CheckConstraint(
            "points_awarded BETWEEN 0 AND 10",
            name="predictions_points_range",
        ),
        CheckConstraint(
            "status IN ('open', 'locked', 'scored')",
            name="predictions_status_values",
        ),
        Index("ix_predictions_user", "user_id"),
        Index(
            "ix_predictions_scoring",
            "innings_id",
            "over_number",
            postgresql_where=text("status <> 'scored'"),
        ),
    )
