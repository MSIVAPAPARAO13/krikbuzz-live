"""Reusable schema building blocks.

Only genuinely shared contracts live here: pagination metadata shared by
future list endpoints (matches, chat history, leaderboard) and the shared
ORM-serialisation base. No generic response wrapper is introduced, so the
agreed API payloads stay exactly as previously reviewed.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    """Base for response schemas serialised from SQLAlchemy objects.

    ``from_attributes`` lets ``Model.model_validate(orm_obj)`` read
    attributes directly; ``populate_by_name`` keeps explicit construction
    by field name working for tests and services.
    """

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class PaginationMeta(BaseModel):
    """Standard pagination metadata for future list endpoints."""

    page: int = Field(ge=1, description="1-based page number")
    page_size: int = Field(ge=1, le=100, description="Rows returned per page")
    total: int = Field(ge=0, description="Total rows available")


__all__ = ["ORMModel", "PaginationMeta", "datetime"]
