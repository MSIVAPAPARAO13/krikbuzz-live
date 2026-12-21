"""Authentication request/response contracts.

Requests accept exactly the agreed fields; ``extra="forbid"`` makes any
attempt to smuggle a role (or any other field) into public signup/login fail
validation. Password policy is enforced here; hashing and JWT creation are
future service work and are intentionally absent.
"""

from typing import Literal  # noqa: F401  (kept for explicit contract notes)

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.user import UserPublic


class SignupRequest(BaseModel):
    """POST /api/auth/signup body: {"email", "password", "name"}."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=50)


class LoginRequest(BaseModel):
    """POST /api/auth/login body: {"email", "password"}."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """Agreed auth response shape: {"token": "...", "user": {...}}."""

    token: str = Field(min_length=1)
    user: UserPublic
