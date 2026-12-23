"""Match service: read foundations plus atomic match creation.

Public identifier contract: external codes such as 'demo' resolve through
the repository; soft-deleted matches stay hidden unless a caller explicitly
asks for history. Internal ids are internal tooling only.

Creation business rules:
- Exactly two distinct, existing teams participate; identical ids raise
  InvalidMatchTeamsError and a missing team raises the existing NotFoundError.
- The public external code is required, trimmed and non-blank; any existing
  match — active or soft-deleted — owning that code is a conflict
  (DuplicateMatchError). Soft-deleted codes are never silently reused or
  automatically restored.
- Format/status values and overs_limit are validated against the approved
  model literals/constraints; PostgreSQL stays authoritative regardless.
- The service stages match + both MatchTeam rows through the repository and
  commits exactly once, so the deferred membership foreign keys and the
  exactly-two/immutability constraint triggers validate one atomic
  transaction. IntegrityError is rolled back and classified only for the
  approved external-code uniqueness constraint; unrelated failures (including
  deferred trigger violations surfaced as DBAPI errors) propagate after
  rollback while the session stays usable.
"""

from dataclasses import dataclass

from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.models import Match
from app.repositories import MatchRepository, TeamRepository
from app.services.errors import (
    DuplicateMatchError,
    InvalidMatchTeamsError,
    NotFoundError,
)

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 20

_MATCH_FORMATS = {"T10", "T20", "ODI", "TEST"}
_MATCH_STATUSES = {"scheduled", "live", "completed", "abandoned"}
_MATCH_UNIQUE_CONSTRAINTS = {"uq_matches_external_code"}


@dataclass(frozen=True)
class MatchListResult:
    """Consistent listing result suitable for a future API response."""

    items: list[Match]
    total: int


class MatchService:
    """Match use cases coordinating MatchRepository and TeamRepository."""

    def __init__(
        self,
        session: Session,
        repository: MatchRepository,
        team_repository: TeamRepository,
    ) -> None:
        self._session = session
        self._repository = repository
        self._team_repository = team_repository

    # ------------------------------------------------------------- creation
    @staticmethod
    def _require_external_code(external_code: str) -> str:
        trimmed = external_code.strip()
        if not trimmed:
            raise ValueError("match external code must not be empty or whitespace-only")
        return trimmed

    @staticmethod
    def _require_overs_limit(overs_limit: int) -> int:
        if not isinstance(overs_limit, int) or overs_limit < 1:
            raise ValueError("match overs limit must be a positive integer")
        return overs_limit

    @staticmethod
    def _is_duplicate_match_violation(exc: IntegrityError) -> bool:
        """Classify only the approved external-code uniqueness constraint."""
        diagnostic = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diagnostic, "constraint_name", None)
        if constraint_name:
            return constraint_name in _MATCH_UNIQUE_CONSTRAINTS
        detail = f"{exc.orig}".lower()
        return any(token in detail for token in _MATCH_UNIQUE_CONSTRAINTS) or (
            "matches" in detail
            and "unique" in detail
            and "external_code" in detail
        )

    def _require_team(self, team_id: int):
        team = self._team_repository.get_by_id(team_id)
        if team is None:
            raise NotFoundError("team", team_id)
        return team

    def create_match(
        self,
        *,
        external_code: str,
        match_format: str,
        team_a_id: int,
        team_b_id: int,
        overs_limit: int = 20,
        venue: str | None = None,
        start_at=None,
        match_status: str = "scheduled",
    ) -> Match:
        """Create a match with exactly two participating teams atomically.

        Raises:
            InvalidMatchTeamsError: team_a_id equals team_b_id.
            NotFoundError: either referenced team does not exist.
            DuplicateMatchError: the external code is already owned by any
                match, active or soft-deleted (pre-check or concurrent race).
            ValueError: blank external code, unsupported format/status or a
                non-positive overs limit.
        """
        normalized_code = self._require_external_code(external_code)
        if match_format not in _MATCH_FORMATS:
            raise ValueError("match format is not a supported value")
        if match_status not in _MATCH_STATUSES:
            raise ValueError("match status is not a supported value")
        self._require_overs_limit(overs_limit)
        if team_a_id == team_b_id:
            raise InvalidMatchTeamsError()

        self._require_team(team_a_id)
        self._require_team(team_b_id)

        # Any existing owner of the code — active or soft-deleted — conflicts;
        # soft-deleted codes are never reused or auto-restored.
        if (
            self._repository.get_by_external_code(
                normalized_code, include_deleted=True
            )
            is not None
        ):
            raise DuplicateMatchError()

        if venue is None:
            normalized_venue = None
        else:
            normalized_venue = venue.strip() or None

        try:
            match = self._repository.create(
                external_code=normalized_code,
                match_format=match_format,
                match_status=match_status,
                team_a_id=team_a_id,
                team_b_id=team_b_id,
                overs_limit=overs_limit,
                venue=normalized_venue,
                start_at=start_at,
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if self._is_duplicate_match_violation(exc):
                raise DuplicateMatchError() from exc
            raise
        except DBAPIError:
            # Deferred trigger/constraint violations (for example a malformed
            # participation cardinality) roll back atomically and propagate.
            self._session.rollback()
            raise
        return match

    # ------------------------------------------------------------- updating
    _UPDATE_FIELD_TO_ATTRIBUTE = {
        "format": "format",
        "status": "status",
        "venue": "venue",
        "start_at": "start_at",
        "overs_limit": "overs_limit",
        "toss_winner_id": "toss_winner_team_id",
        "toss_decision": "toss_decision",
        "winner_id": "winner_team_id",
        "result_summary": "result_summary",
    }

    def update_match(self, match_id: int, changes: dict[str, object]) -> Match:
        """Apply a partial update of permitted match details and commit once.

        ``changes`` maps PATCH schema field names to explicitly supplied
        values (omitted fields are absent; explicit ``None`` clears nullable
        columns). Immutable fields are rejected defensively even though the
        request schema already forbids them.

        Raises:
            NotFoundError: the active match does not exist.
            InvalidMatchTeamsError: a supplied team reference is not one of
                this match's two participating teams.
            ValueError: an unsupported field or an invalid format/status,
                overs limit, toss decision or team reference was supplied.
        """
        match = self.get_match(match_id)

        staged: dict[str, object] = {}
        for field, value in changes.items():
            if field not in self._UPDATE_FIELD_TO_ATTRIBUTE:
                raise ValueError("match update contains an unsupported field")
            attribute = self._UPDATE_FIELD_TO_ATTRIBUTE[field]
            if field in {"format", "status"}:
                if value is None:
                    raise ValueError("match update value must not be null")
                allowed = (
                    _MATCH_FORMATS if field == "format" else _MATCH_STATUSES
                )
                if value not in allowed:
                    raise ValueError("match update value is not a supported value")
            elif field == "overs_limit":
                if not isinstance(value, int) or value < 1:
                    raise ValueError("match overs limit must be a positive integer")
            elif field == "toss_decision":
                if value is not None and value not in {"bat", "bowl"}:
                    raise ValueError("toss decision is not a supported value")
            elif field in {"toss_winner_id", "winner_id"}:
                if value is not None:
                    if not isinstance(value, int) or value < 1:
                        raise ValueError("team reference must be a positive id")
                    participants = {match.team_a_id, match.team_b_id}
                    if value not in participants:
                        raise InvalidMatchTeamsError()
            elif field in {"venue", "result_summary"}:
                if value is not None:
                    value = str(value).strip() or None
            staged[attribute] = value

        try:
            updated = self._repository.update(match, staged)
            self._session.commit()
        except (IntegrityError, DBAPIError):
            self._session.rollback()
            raise
        return updated

    # ---------------------------------------------------------- retrieval
    def get_match(self, match_id: int) -> Match:
        """Return the active match with the internal id or raise NotFoundError."""
        match = self._repository.get_by_id(match_id)
        if match is None:
            raise NotFoundError("match", match_id)
        return match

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

    # ------------------------------------------------------------ listing
    def list_matches(
        self,
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        status: str | None = None,
    ) -> MatchListResult:
        """Return one deterministic page of active matches plus total count."""
        if not isinstance(limit, int) or limit < 1 or limit > MAX_PAGE_SIZE:
            raise ValueError("match list limit must be between 1 and 100")
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("match list offset must be zero or greater")
        return MatchListResult(
            items=self._repository.list_active(
                status=status, limit=limit, offset=offset
            ),
            total=self._repository.count_active(status=status),
        )

    def list_active_matches(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Match]:
        """Return active (non-soft-deleted) matches (legacy convenience API)."""
        return self._repository.list_active(
            status=status, limit=limit, offset=offset
        )

    def participating_teams(self, matches: list[Match]) -> dict[int, "Team"]:
        """Return participating Team models for the matches in one batch.

        The router uses this mapping to assemble the public nested team
        payloads; SQL stays inside repositories/services, avoiding N+1
        lookups for team_a/team_b references across a listed page.
        """
        from app.models import Team  # local import avoids model import cycles

        team_ids = {
            team_id
            for match in matches
            for team_id in (match.team_a_id, match.team_b_id)
        }
        rows = self._team_repository.get_by_ids(sorted(team_ids))
        return {team.id: team for team in rows}


def build_match_service(session: Session) -> MatchService:
    """Factory used by FastAPI dependency providers."""
    return MatchService(
        session,
        MatchRepository(session),
        TeamRepository(session),
    )
