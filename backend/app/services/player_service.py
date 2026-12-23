"""Player service: reference-data business rules and transaction ownership.

Model-driven rules:
- Players are globally registered reference data owned by one team; squad
  participation lives in the separate historical ``match_players`` rows and
  is never created, modified or deleted here.
- Duplicate identity is team-scoped ``(team_id, name)``; the same name may be
  registered for another team.
- Team references are validated through TeamRepository lookups and surface
  the existing transport-independent NotFoundError; the database FK
  ``fk_players_team`` remains the final protection.
- Role values are validated up front against the approved literal set; the
  database CHECK ``players_role_values`` stays authoritative regardless.

Transaction handling mirrors TeamService/AuthService: the service stages via
the repository, commits exactly once on success, rolls back on IntegrityError,
reclassifies only the approved player uniqueness constraint
(``uq_players_team_name``) as DuplicatePlayerError, and lets unrelated
integrity failures propagate while keeping the session usable. No FastAPI
types are imported.
"""

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Player
from app.repositories import PlayerRepository, TeamRepository
from app.services.errors import DuplicatePlayerError, NotFoundError

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 20

_ALLOWED_ROLES = {"batter", "bowler", "all_rounder", "wicket_keeper"}
_PLAYER_UNIQUE_CONSTRAINTS = {"uq_players_team_name"}


@dataclass(frozen=True)
class PlayerListResult:
    """Consistent listing result suitable for a future API response."""

    items: list[Player]
    total: int


def _optional_text(value: str | None) -> str | None:
    """Trim optional metadata; blank input becomes NULL."""
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


class PlayerService:
    """Player use cases coordinating PlayerRepository and TeamRepository."""

    def __init__(
        self,
        session: Session,
        repository: PlayerRepository,
        team_repository: TeamRepository,
    ) -> None:
        self._session = session
        self._repository = repository
        self._team_repository = team_repository

    @staticmethod
    def _require_name(value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("player name must not be empty or whitespace-only")
        return trimmed

    @staticmethod
    def _require_role(role: str | None) -> str | None:
        normalized = _optional_text(role)
        if normalized is not None and normalized not in _ALLOWED_ROLES:
            raise ValueError("player role is not a supported value")
        return normalized

    @staticmethod
    def _is_duplicate_player_violation(exc: IntegrityError) -> bool:
        """Classify only the approved player uniqueness constraint."""
        diagnostic = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diagnostic, "constraint_name", None)
        if constraint_name:
            return constraint_name in _PLAYER_UNIQUE_CONSTRAINTS
        detail = f"{exc.orig}".lower()
        return any(token in detail for token in _PLAYER_UNIQUE_CONSTRAINTS) or (
            "players" in detail
            and "unique" in detail
            and "name" in detail
            and "team_id" in detail
        )

    def _require_team(self, team_id: int):
        team = self._team_repository.get_by_id(team_id)
        if team is None:
            raise NotFoundError("team", team_id)
        return team

    def create_player(
        self,
        *,
        team_id: int,
        name: str,
        role: str | None = None,
        batting_style: str | None = None,
        bowling_style: str | None = None,
    ) -> Player:
        """Create a globally registered player for an existing team.

        Raises:
            NotFoundError: the referenced team does not exist.
            DuplicatePlayerError: the team already has a player with this
                name (pre-check or concurrent-race unique violation).
            ValueError: the name is blank or the role is unsupported.
        """
        normalized_name = self._require_name(name)
        normalized_role = self._require_role(role)
        normalized_batting = _optional_text(batting_style)
        normalized_bowling = _optional_text(bowling_style)

        self._require_team(team_id)
        if self._repository.get_by_team_and_name(team_id, normalized_name) is not None:
            raise DuplicatePlayerError()

        try:
            player = self._repository.create(
                team_id=team_id,
                name=normalized_name,
                role=normalized_role,
                batting_style=normalized_batting,
                bowling_style=normalized_bowling,
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if self._is_duplicate_player_violation(exc):
                raise DuplicatePlayerError() from exc
            raise
        return player

    def get_player(self, player_id: int) -> Player:
        """Return the player with the internal id or raise NotFoundError."""
        player = self._repository.get_by_id(player_id)
        if player is None:
            raise NotFoundError("player", player_id)
        return player

    def list_players(
        self,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        team_id: int | None = None,
    ) -> PlayerListResult:
        """Return one deterministic page of players plus the total count."""
        if not isinstance(limit, int) or limit < 1 or limit > MAX_PAGE_SIZE:
            raise ValueError("player list limit must be between 1 and 100")
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("player list offset must be zero or greater")
        if team_id is not None:
            self._require_team(team_id)
        return PlayerListResult(
            items=self._repository.list_players(
                limit=limit, offset=offset, team_id=team_id
            ),
            total=self._repository.count(team_id=team_id),
        )


def build_player_service(session: Session) -> PlayerService:
    """Factory used by FastAPI dependency providers."""
    return PlayerService(
        session,
        PlayerRepository(session),
        TeamRepository(session),
    )
