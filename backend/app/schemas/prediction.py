"""Prediction contracts.

The public API uses the string bucket labels ('0-5', '6-10', '11+') exactly
as agreed; the database stores numeric buckets 1/2/3. The two helpers below
perform only that contract mapping (no scoring logic). One-prediction-per-
fan-per-over enforcement and locking are future service responsibilities.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PredictionBucket = Literal["0-5", "6-10", "11+"]
PredictionStatus = Literal["open", "locked", "scored"]

BUCKET_TO_DB = {"0-5": 1, "6-10": 2, "11+": 3}
DB_TO_BUCKET = {value: key for key, value in BUCKET_TO_DB.items()}


def to_db_bucket(bucket: str) -> int:
    """Map a public bucket label to the stored numeric bucket."""
    try:
        return BUCKET_TO_DB[bucket]
    except KeyError as exc:
        raise ValueError(f"Unknown prediction bucket: {bucket!r}") from exc


def from_db_bucket(value: int) -> str:
    """Map a stored numeric bucket to its public label."""
    try:
        return DB_TO_BUCKET[value]
    except KeyError as exc:
        raise ValueError(f"Unknown stored prediction bucket: {value!r}") from exc


class PredictionCreate(BaseModel):
    """POST prediction body: {"innings": ..., "over": ..., "bucket": ...}."""

    model_config = ConfigDict(extra="forbid")

    innings: int = Field(ge=1, le=4)
    over: int = Field(ge=1)
    bucket: PredictionBucket


class PredictionPublic(BaseModel):
    """Prediction representation using public bucket labels."""

    innings: int = Field(ge=1, le=4)
    over: int = Field(ge=1)
    bucket: PredictionBucket
    status: PredictionStatus
    points: int = Field(default=0, ge=0, le=10)
    actual_bucket: PredictionBucket | None = None


class PredictionListResponse(BaseModel):
    """Collection of the authenticated fan's predictions for a match."""

    predictions: list[PredictionPublic]
