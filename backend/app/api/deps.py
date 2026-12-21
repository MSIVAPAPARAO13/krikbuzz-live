"""FastAPI dependency providers for repositories and services.

Routers will depend on these providers (e.g. ``service: MatchService =
Depends(get_match_service)``). Each request reuses the single application
engine through ``get_db``; sessions are never cached globally and services
are constructed per request from that session.
"""

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.auth_service import AuthService, build_auth_service
from app.services.match_service import MatchService, build_match_service
from app.services.user_service import UserService, build_user_service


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


def get_user_service(
    session: Session = Depends(get_db),
) -> UserService:
    return build_user_service(session)


def get_match_service(
    session: Session = Depends(get_db),
) -> MatchService:
    return build_match_service(session)


def get_auth_service(
    session: Session = Depends(get_db),
) -> AuthService:
    return build_auth_service(session)
