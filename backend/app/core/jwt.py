"""JWT access-token creation and validation (HS256 via PyJWT).

Security rules implemented here:

- Algorithm is fixed to HS256 in code; decoding only ever accepts HS256, so
  tokens signed with ``none`` or any other algorithm are rejected before any
  payload is trusted.
- The signing secret comes from settings (``JWT_SECRET_KEY``, a SecretStr).
  It is never hardcoded, defaulted to an insecure value, logged or echoed in
  errors. Missing, empty or shorter-than-32-character secrets raise
  ``TokenConfigurationError`` instead of producing weakly signed tokens.
- Claims are minimal: ``sub`` (user id as a string), ``iat``, ``exp`` and
  ``type: "access"``. No email, password, password hash or role claim is
  embedded; authorization will read the current role from the database so role
  changes cannot leave stale permissions inside issued tokens.
- Errors are translated into two transport-independent exceptions with
  deliberately generic messages (no token payload, signature or secret
  material): ``TokenValidationError`` for invalid/expired/tampered/foreign
  tokens and ``TokenConfigurationError`` for unusable signing configuration.
  Unrelated programming errors propagate untouched.

Out of scope (later steps): issuing tokens inside AuthService, HTTP
endpoints, OAuth2 password flows, current-user dependencies, refresh tokens
and revocation.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

import jwt as pyjwt

from app.core.config import get_settings
from app.core.config import Settings  # re-exported for typing clarity

JWT_ALGORITHM = "HS256"
TOKEN_TYPE_ACCESS = "access"
_MIN_SECRET_CHARACTERS = 32


class TokenValidationError(ValueError):
    """A presented access token is invalid, expired or mistyped."""


class TokenConfigurationError(RuntimeError):
    """The JWT signing configuration is missing or too weak to use."""


def _require_signing_secret() -> str:
    """Return the configured signing secret or raise a configuration error.

    Pydantic's SecretStr keeps the value out of logs/reprs; the checks here
    make weak configuration fail loudly at token time (never silently).
    """
    secret = get_settings().jwt_secret_key
    if secret is None:
        raise TokenConfigurationError(
            "JWT signing secret is not configured; set JWT_SECRET_KEY to a "
            "strong random value of at least 32 characters"
        )
    value = secret.get_secret_value()
    if not value:
        raise TokenConfigurationError(
            "JWT signing secret is empty; set JWT_SECRET_KEY to a strong "
            "random value of at least 32 characters"
        )
    if len(value) < _MIN_SECRET_CHARACTERS:
        raise TokenConfigurationError(
            "JWT signing secret is too weak; it must be at least 32 "
            "characters"
        )
    return value


def create_access_token(user_id: int) -> str:
    """Create a signed HS256 access token for the given internal user id.

    Raises:
        TokenValidationError: when the user id is not a positive integer.
        TokenConfigurationError: when the signing secret is missing or weak.
    """
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
        raise TokenValidationError("token subject must be a positive user id")

    settings = get_settings()
    secret = _require_signing_secret()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.jwt_access_token_expire_minutes)
    claims = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "type": TOKEN_TYPE_ACCESS,
    }
    return pyjwt.encode(claims, secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Verify an access token and return its verified claims.

    Signature verification, algorithm pinning (HS256 only), expiration and
    required-claim enforcement all happen inside PyJWT's verified decode; the
    claim-shape checks afterwards pin the exact contract before anything is
    returned.

    Raises:
        TokenValidationError: for malformed, tampered, expired,
            unsupported-algorithm, foreign-secret or mistyped tokens.
        TokenConfigurationError: when the signing secret is missing or weak.
    """
    secret = _require_signing_secret()
    try:
        payload = pyjwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "iat", "exp", "type"]},
        )
    except pyjwt.PyJWTError:
        # Covers DecodeError, ExpiredSignatureError, InvalidSignatureError,
        # InvalidAlgorithmError and friends. The generic message intentionally
        # leaks neither the token nor any cryptographic detail.
        raise TokenValidationError("access token is invalid or expired") from None

    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject:
        raise TokenValidationError("access token is invalid or expired")
    if payload.get("type") != TOKEN_TYPE_ACCESS:
        raise TokenValidationError("access token is invalid or expired")

    return {
        "sub": subject,
        "type": TOKEN_TYPE_ACCESS,
        "iat": payload["iat"],
        "exp": payload["exp"],
    }


def user_id_from_claims(claims: dict[str, Any]) -> int:
    """Return the internal user id carried by verified access-token claims.

    Raises:
        TokenValidationError: when the subject is not a positive integer id.
    """
    try:
        user_id = int(claims["sub"])
    except (KeyError, TypeError, ValueError):
        raise TokenValidationError("access token is invalid or expired") from None
    if user_id <= 0:
        raise TokenValidationError("access token is invalid or expired")
    return user_id


__all__ = [
    "JWT_ALGORITHM",
    "TOKEN_TYPE_ACCESS",
    "TokenConfigurationError",
    "TokenValidationError",
    "create_access_token",
    "decode_access_token",
    "user_id_from_claims",
    "Settings",
]
