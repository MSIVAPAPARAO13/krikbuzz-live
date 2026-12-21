"""Public authentication endpoints: signup and login.

Transport responsibilities only: validate requests with the existing
Pydantic schemas, delegate to AuthService, issue an access token with the
Step 3 JWT utility for successful operations only, translate service domain
errors into HTTP responses with deliberately generic details, and serialize
the agreed {"token", "user"} payload with safe user fields.

Security posture at this boundary:
- No role is accepted from requests; signup always yields the service's
  server-assigned 'fan' role.
- Passwords, raw JWTs and signing secrets are never logged; error bodies
  never include credentials, SQL, stack traces or secret material.
- Domain errors stay service-level; only this router maps them to HTTP.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_auth_service
from app.core.config import get_settings
from app.core.jwt import TokenConfigurationError, create_access_token
from app.schemas.auth import AuthUserResponse, LoginRequest, SignupRequest, TokenResponse
from app.services.auth_service import AuthUserResult, AuthService
from app.services.errors import DuplicateEmailError, InvalidCredentialsError

settings = get_settings()

router = APIRouter(prefix=f"{settings.api_prefix}/auth", tags=["auth"])

_UNAVAILABLE_DETAIL = "authentication is temporarily unavailable"


def _payload(result: AuthUserResult) -> TokenResponse:
    """Build the agreed token+safe-user payload for a successful result.

    The token is created strictly after the service operation succeeded;
    ``display_name`` is mapped to the public ``name`` field exactly once,
    at this API boundary.
    """
    token = create_access_token(result.id)
    return TokenResponse(
        token=token,
        user=AuthUserResponse(
            id=result.id,
            email=result.email,
            name=result.display_name,
            role=result.role,
        ),
    )


def _configuration_failure() -> HTTPException:
    """Generic 500 for unusable JWT configuration; never leaks the cause."""
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=_UNAVAILABLE_DETAIL,
    )


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(
    payload: SignupRequest,
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Register a new fan account and return an access token."""
    try:
        result = service.signup(
            email=payload.email, password=payload.password, name=payload.name
        )
    except DuplicateEmailError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="an account with this email already exists",
        ) from None
    try:
        return _payload(result)
    except TokenConfigurationError:
        raise _configuration_failure() from None


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    """Authenticate credentials and return an access token."""
    try:
        result = service.login(email=payload.email, password=payload.password)
    except InvalidCredentialsError:
        # Unknown email, wrong password and inactive accounts share one
        # public response so registration status cannot be enumerated.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid email or password",
        ) from None
    try:
        return _payload(result)
    except TokenConfigurationError:
        raise _configuration_failure() from None
