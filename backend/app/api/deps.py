"""FastAPI dependency providers for repositories, services and auth.

Routers depend on these providers (e.g. ``service: MatchService =
Depends(get_match_service)``). Each request reuses the single application
engine through ``get_db``; sessions are never cached globally and services
are constructed per request from that session.

``get_current_user`` authenticates requests with the Step 3 JWT utility:
- Bearer extraction uses FastAPI's HTTPBearer with auto_error=False so every
  missing/misformatted credential case can be translated uniformly;
- token verification, algorithm pinning and claim shaping stay in
  ``app.core.jwt``;
- user lookup reuses ``UserRepository.get_by_id`` through the existing
  repository provider (one session, no second engine);
- the verified JWT subject is the only trusted identity source; user ids
  from bodies/headers are never honoured, and any role claim in a token is
  ignored (authorization reads the database role in a later step).

Role-based authorization (Step 6) adds two thin dependencies on top of
``get_current_user``: ``get_current_admin`` and ``get_current_fan``. They
read the freshly loaded database user's ``role`` field — never JWT claims,
request bodies, query parameters, headers or frontend state — and return the
same SQLAlchemy User object for the required role or raise a generic 403
``insufficient permissions``. Authentication failures keep producing 401;
403 is reserved for an authenticated, active user lacking the required
role. ``fan`` and ``admin`` are separate explicit roles with no hierarchy.
"""

import ipaddress
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.jwt import (
    TokenValidationError,
    decode_access_token,
    user_id_from_claims,
)
from app.db.session import SessionLocal, get_db
from app.services.ask_match_service import AskMatchService
from app.services.auth_service import AuthService, build_auth_service
from app.services.chat_moderation_service import ChatModerationService
from app.services.chat_service import ChatService, RedisChatRateLimiter, build_chat_service
from app.services.innings_service import InningsService, build_innings_service
from app.services.match_service import MatchService, build_match_service
from app.services.player_service import PlayerService, build_player_service
from app.services.prediction_service import PredictionService, build_prediction_service
from app.services.scoring_service import ScoringService, build_scoring_service
from app.services.squad_service import SquadService, build_squad_service
from app.services.team_service import TeamService, build_team_service
from app.services.user_service import UserService, build_user_service

_bearer_scheme = HTTPBearer(auto_error=False)

_CREDENTIALS_DETAIL = "could not validate credentials"
_WWW_AUTHENTICATE_BEARER = {"WWW-Authenticate": "Bearer"}


def get_user_repository(
    session: Session = Depends(get_db),
):
    from app.repositories import UserRepository

    return UserRepository(session)


def get_match_repository(
    session: Session = Depends(get_db),
):
    from app.repositories import MatchRepository

    return MatchRepository(session)


def get_team_repository(
    session: Session = Depends(get_db),
):
    from app.repositories import TeamRepository

    return TeamRepository(session)


def get_player_repository(
    session: Session = Depends(get_db),
):
    from app.repositories import PlayerRepository

    return PlayerRepository(session)


def get_user_service(
    session: Session = Depends(get_db),
) -> UserService:
    return build_user_service(session)


def get_match_service(
    session: Session = Depends(get_db),
) -> MatchService:
    return build_match_service(session)


def get_team_service(
    session: Session = Depends(get_db),
) -> TeamService:
    return build_team_service(session)


def get_player_service(
    session: Session = Depends(get_db),
) -> PlayerService:
    return build_player_service(session)


def get_innings_service(
    session: Session = Depends(get_db),
) -> InningsService:
    return build_innings_service(session)


def get_squad_service(
    session: Session = Depends(get_db),
) -> SquadService:
    return build_squad_service(session)


def get_scoring_service(
    request: Request,
    session: Session = Depends(get_db),
) -> ScoringService:
    enqueuer = getattr(request.app.state, "commentary_enqueuer", None)
    return build_scoring_service(session, commentary_enqueuer=enqueuer)


def get_prediction_service(
    session: Session = Depends(get_db),
) -> PredictionService:
    return build_prediction_service(session)


def get_chat_service(request: Request) -> ChatService:
    session_factory = getattr(request.app.state, "db_session_factory", None) or SessionLocal
    redis_mgr = request.app.state.redis_manager
    realtime_hub = request.app.state.realtime
    ai_provider = getattr(request.app.state, "ai_provider", None)
    mod_service = ChatModerationService(provider=ai_provider)
    return build_chat_service(
        session_factory=session_factory,
        redis_client_provider=lambda: redis_mgr.client,
        publisher=realtime_hub.publish_ball,
        moderation_service=mod_service,
    )


def get_ask_match_service(request: Request) -> AskMatchService:
    session_factory = getattr(request.app.state, "db_session_factory", None) or SessionLocal
    ai_provider = getattr(request.app.state, "ai_provider", None)
    return AskMatchService(
        session_factory=session_factory,
        provider=ai_provider,
    )


def get_ask_rate_limiter(request: Request) -> RedisChatRateLimiter:
    cfg = get_settings()
    redis_mgr = request.app.state.redis_manager
    return RedisChatRateLimiter(
        lambda: redis_mgr.client,
        max_messages=cfg.ask_rate_limit_max_requests,
        window_seconds=cfg.ask_rate_limit_window_seconds,
        key_prefix="krikbuzz:ratelimit:ask",
    )


def resolve_client_ip(request: Request, trusted_proxy_ips: list[str]) -> str:
    """Resolve caller IP without trusting spoofed X-Forwarded-For from untrusted peers."""
    peer_ip = request.client.host if request.client and request.client.host else "unknown"
    trusted = {ip.strip() for ip in trusted_proxy_ips if ip and ip.strip()}
    if peer_ip not in trusted:
        return peer_ip

    xff = request.headers.get("x-forwarded-for", "")
    if not xff:
        return peer_ip

    candidates = [part.strip() for part in xff.split(",") if part.strip()]
    for raw_ip in reversed(candidates):
        try:
            parsed = str(ipaddress.ip_address(raw_ip))
        except ValueError:
            continue
        if parsed not in trusted:
            return parsed
    return peer_ip


def get_optional_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    repository=Depends(get_user_repository),
):
    """Return active User when a valid Bearer JWT is supplied, else None."""
    if credentials is None or not credentials.credentials or not credentials.credentials.strip():
        return None
    if credentials.scheme.lower() != "bearer":
        return None
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = user_id_from_claims(claims)
    except TokenValidationError:
        return None

    from app.repositories import UserRepository

    assert isinstance(repository, UserRepository)
    user = repository.get_by_id(user_id)
    if user is None or not user.is_active:
        return None
    return user


def get_player_service(
    session: Session = Depends(get_db),
) -> PlayerService:
    return build_player_service(session)


def get_auth_service(
    session: Session = Depends(get_db),
) -> AuthService:
    return build_auth_service(session)


def _credentials_failure() -> HTTPException:
    """Uniform 401 for every authentication failure; leaks nothing."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=_CREDENTIALS_DETAIL,
        headers=_WWW_AUTHENTICATE_BEARER,
    )


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    repository=Depends(get_user_repository),
):
    """Return the authenticated, active User for the request's Bearer token.

    Failure cases all yield the same generic 401 with
    ``WWW-Authenticate: Bearer``: missing Authorization header, non-Bearer
    scheme, empty/blank credentials, malformed/expired/tampered/foreign-secret
    or mistyped tokens, invalid subjects, unknown users and inactive users.
    Infrastructure failures (database unavailability) propagate untouched as
    server-side errors rather than being misreported as bad credentials.
    """
    if credentials is None or not credentials.credentials or not credentials.credentials.strip():
        raise _credentials_failure()
    if credentials.scheme.lower() != "bearer":
        raise _credentials_failure()

    try:
        claims = decode_access_token(credentials.credentials)
        user_id = user_id_from_claims(claims)
    except TokenValidationError:
        raise _credentials_failure() from None

    from app.repositories import UserRepository  # local import avoids cycles

    assert isinstance(repository, UserRepository)
    user = repository.get_by_id(user_id)
    if user is None or not user.is_active:
        raise _credentials_failure()
    return user


_INSUFFICIENT_PERMISSIONS_DETAIL = "insufficient permissions"


def _forbidden() -> HTTPException:
    """Uniform 403 for authenticated users without the required role."""
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=_INSUFFICIENT_PERMISSIONS_DETAIL,
    )


def get_current_admin(
    current_user=Depends(get_current_user),
):
    """Return the authenticated User when the database role is 'admin'.

    Raises HTTP 403 with a generic detail for any other role; authentication
    failures already surface as 401 from ``get_current_user``.
    """
    if current_user.role != "admin":
        raise _forbidden()
    return current_user


def get_current_fan(
    current_user=Depends(get_current_user),
):
    """Return the authenticated User when the database role is 'fan'.

    Raises HTTP 403 with a generic detail for any other role; authentication
    failures already surface as 401 from ``get_current_user``.
    """
    if current_user.role != "fan":
        raise _forbidden()
    return current_user
