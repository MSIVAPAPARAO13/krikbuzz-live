"""Authentication request/response contracts.

Requests accept exactly the agreed fields; ``extra="forbid"`` makes any
attempt to smuggle a role (or any other field) into public signup/login fail
validation. Password policy is enforced here; hashing and JWT creation are
future service work and are intentionally absent.

Password whitespace policy (audited requirement):
- Passwords are NEVER stripped, lowercased, normalised or otherwise mutated;
  they must reach the future hashing/auth service byte-for-byte as supplied.
- A password that is empty or consists only of whitespace is rejected
  explicitly (a length check alone cannot catch whitespace-only values).
- Consequently these request models do not enable ``str_strip_whitespace``;
  the ``name`` field trims itself via an explicit validator instead, and
  emails must be supplied without surrounding whitespace (``EmailStr``
  otherwise rejects them, which is the desired strict behaviour).
"""

from pydantic import BaseModel, EmailStr, Field, field_validator


def _reject_blank_password(value: str) -> str:
    if not value.strip():
        raise ValueError("password must not be empty or whitespace-only")
    return value


class SignupRequest(BaseModel):
    """POST /api/auth/signup body: {"email", "password", "name"}."""

    model_config = {"extra": "forbid"}

    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=50)

    @field_validator("password")
    @classmethod
    def _password_not_blank(cls, value: str) -> str:
        return _reject_blank_password(value)

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("name must not be empty or whitespace-only")
        return trimmed


class LoginRequest(BaseModel):
    """POST /api/auth/login body: {"email", "password"}."""

    model_config = {"extra": "forbid"}

    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("password")
    @classmethod
    def _password_not_blank(cls, value: str) -> str:
        return _reject_blank_password(value)


class AuthUserResponse(BaseModel):
    """Safe user object inside auth responses.

    API-boundary contract only: the service layer keeps ``display_name``,
    and this schema maps it to the agreed public field ``name``. It carries
    no password material and no database-only attributes.
    """

    id: int = Field(ge=1)
    email: EmailStr
    name: str = Field(min_length=1, max_length=50)
    role: str = Field(pattern="^(fan|admin)$")


class TokenResponse(BaseModel):
    """Agreed auth response shape: {"token": "...", "user": {...}}."""

    token: str = Field(min_length=1)
    user: AuthUserResponse
