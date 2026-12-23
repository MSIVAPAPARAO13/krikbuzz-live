"""Team service: reference-data business rules and transaction ownership.

Business rules:
- Creation validates non-blank name/short_name (trimmed) and rejects
  duplicates for either unique key up front, translating the concurrent-race
  database violation into the same domain error afterwards.
- Retrieval raises the existing transport-independent NotFoundError.
- Listing validates pagination bounds and returns a stable, API-ready result
  (items plus total count).

Transaction handling: the service is the sole owner of the write boundary.
It commits after a successful staged create, rolls back on any IntegrityError,
and reclassifies only the two approved team uniqueness constraints
(``uq_teams_name`` / ``uq_teams_short_name``) as DuplicateTeamError;
unrelated integrity failures propagate untouched after rollback, and the
session stays usable. No FastAPI types are imported here.
"""

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Team
from app.repositories import TeamRepository
from app.services.errors import DuplicateTeamError, NotFoundError

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 20

_TEAM_UNIQUE_CONSTRAINTS = {"uq_teams_name", "uq_teams_short_name"}


@dataclass(frozen=True)
class TeamListResult:
    """Consistent listing result suitable for a future API response."""

    items: list[Team]
    total: int


class TeamService:
    """Team use cases coordinating TeamRepository."""

    def __init__(self, session: Session, repository: TeamRepository) -> None:
        self._session = session
        self._repository = repository

    @staticmethod
    def _require_reference_value(value: str, field: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError(f"team {field} must not be empty or whitespace-only")
        return trimmed

    @staticmethod
    def _is_duplicate_team_violation(exc: IntegrityError) -> bool:
        """Classify only the approved team uniqueness constraints."""
        diagnostic = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diagnostic, "constraint_name", None)
        if constraint_name:
            return constraint_name in _TEAM_UNIQUE_CONSTRAINTS
        detail = f"{exc.orig}".lower()
        return any(token in detail for token in _TEAM_UNIQUE_CONSTRAINTS) or (
            "teams" in detail
            and "unique" in detail
            and ("name" in detail or "short_name" in detail)
        )

    def create_team(self, name: str, short_name: str) -> Team:
        """Create a team and return the persisted model.

        Raises:
            DuplicateTeamError: the name or short name is already taken,
                whether detected by the pre-check or, under a concurrent
                insert race, by the database unique constraints.
            ValueError: a required reference value is blank.
        """
        normalized_name = self._require_reference_value(name, "name")
        normalized_short_name = self._require_reference_value(short_name, "short_name")

        if self._repository.get_by_name(normalized_name) is not None:
            raise DuplicateTeamError()
        if self._repository.get_by_short_name(normalized_short_name) is not None:
            raise DuplicateTeamError()

        try:
            team = self._repository.create(
                name=normalized_name, short_name=normalized_short_name
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if self._is_duplicate_team_violation(exc):
                raise DuplicateTeamError() from exc
            raise
        return team

    def get_team(self, team_id: int) -> Team:
        """Return the team with the internal id or raise NotFoundError."""
        team = self._repository.get_by_id(team_id)
        if team is None:
            raise NotFoundError("team", team_id)
        return team

    def list_teams(
        self, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0
    ) -> TeamListResult:
        """Return one deterministic page of teams plus the total count."""
        if not isinstance(limit, int) or limit < 1 or limit > MAX_PAGE_SIZE:
            raise ValueError("team list limit must be between 1 and 100")
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("team list offset must be zero or greater")
        return TeamListResult(
            items=self._repository.list_teams(limit=limit, offset=offset),
            total=self._repository.count(),
        )


def build_team_service(session: Session) -> TeamService:
    """Factory used by FastAPI dependency providers."""
    return TeamService(session, TeamRepository(session))
