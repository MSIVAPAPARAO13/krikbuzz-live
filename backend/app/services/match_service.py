"""Match service (read-only foundation).

Resolves the public identifier contract: external codes such as 'demo' (and,
for internal tooling, numeric internal ids) map to ORM Match rows while
soft-deleted matches stay hidden unless a caller explicitly asks for
history. No write operations exist yet; future writes (status transitions,
sequence allocation, soft delete/restore) will commit here.
"""

from sqlalchemy.orm import Session

from app.models import Match
from app.repositories import MatchRepository
from app.services.errors import NotFoundError


class MatchService:
    """Read-oriented match use cases."""

    def __init__(self, repository: MatchRepository) -> None:
        self._repository = repository

    def get_match_by_external_code(
        self, external_code: str, *, include_deleted: bool = False
    ) -> Match | None:
        """Return the match for the public identifier, or None."""
        return self._repository.get_by_external_code(
            external_code, include_deleted=include_deleted
        )

    def require_match_by_external_code(
        self, external_code: str, *, include_deleted: bool = False
    ) -> Match:
        """Return the match for the identifier or raise NotFoundError."""
        match = self._repository.get_by_external_code(
            external_code, include_deleted=include_deleted
        )
        if match is None:
            raise NotFoundError("match", external_code)
        return match

    def list_active_matches(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Match]:
        """Return active (non-soft-deleted) matches."""
        return self._repository.list_active(
            status=status, limit=limit, offset=offset
        )


def build_match_service(session: Session) -> MatchService:
    """Factory used by FastAPI dependency providers."""
    return MatchService(MatchRepository(session))
