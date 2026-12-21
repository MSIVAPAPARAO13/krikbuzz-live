"""Public user representations.

The signup contract supplies email/password/name; the stored ``name`` maps
to ``display_name``. Role is server-assigned ('fan' for public signup), so
the public schema exposes it read-only and public request schemas never
accept it. ``password_hash`` deliberately has no schema representation.
"""

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field

from app.schemas.common import ORMModel

UserRole = Literal["fan", "admin"]


class UserPublic(ORMModel):
    """Safe user representation for authentication and leaderboard payloads."""

    id: int = Field(ge=1)
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=50)
    role: UserRole = "fan"
    is_active: bool = True
    created_at: datetime
