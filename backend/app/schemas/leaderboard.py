"""Leaderboard response contracts.

Grounded in the product requirements: ranked users with accumulated points
and prediction statistics (exact bucket hits score 10, adjacent buckets score
3). Aggregation itself is future service work.
"""

from pydantic import BaseModel, Field

from app.schemas.common import PaginationMeta


class LeaderboardEntry(BaseModel):
    """One ranked fan."""

    rank: int = Field(ge=1)
    user_id: int = Field(ge=1)
    display_name: str = Field(min_length=1, max_length=50)
    points: int = Field(ge=0)
    exact_hits: int = Field(default=0, ge=0)
    adjacent_hits: int = Field(default=0, ge=0)
    total_predictions: int = Field(default=0, ge=0)


class LeaderboardResponse(BaseModel):
    """Leaderboard payload with optional pagination metadata."""

    entries: list[LeaderboardEntry] = Field(default_factory=list)
    meta: PaginationMeta | None = None
