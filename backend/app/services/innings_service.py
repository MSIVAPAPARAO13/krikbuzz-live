"""Innings service: innings creation/retrieval business rules.

Rules (database remains the final protection):
- The match must exist and be active; soft-deleted matches are historical.
- Batting and bowling teams must be two distinct participating teams. The
  bowling side may be omitted, in which case the other participant is used.
- Innings numbers are allocated sequentially 1..4 (``uq_innings_match_number``
  is the database backstop), so duplicates are impossible by construction
  and exceeding four innings fails validation.
- ``target_runs`` must be positive when supplied; no scoring or lifecycle
  transitions happen here.
"""

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Innings, Team
from app.repositories import InningsRepository, MatchRepository, TeamRepository
from app.services.errors import (
    DuplicateInningsError,
    NotFoundError,
)

_INNINGS_UNIQUE_CONSTRAINTS = {"uq_innings_match_number"}


@dataclass(frozen=True)
class InningsResult:
    innings: Innings
    teams: dict[int, Team]


@dataclass(frozen=True)
class InningsListResult:
    items: list[Innings]
    teams: dict[int, Team]


class InningsService:
    """Innings use cases coordinating match/team repositories."""

    def __init__(
        self,
        session: Session,
        repository: InningsRepository,
        match_repository: MatchRepository,
        team_repository: TeamRepository,
    ) -> None:
        self._session = session
        self._repository = repository
        self._match_repository = match_repository
        self._team_repository = team_repository

    def _active_match(self, match_id: int):
        match = self._match_repository.get_by_id(match_id)
        if match is None:
            raise NotFoundError("match", match_id)
        return match

    @staticmethod
    def _is_duplicate_innings_violation(exc: IntegrityError) -> bool:
        diagnostic = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diagnostic, "constraint_name", None)
        if constraint_name:
            return constraint_name in _INNINGS_UNIQUE_CONSTRAINTS
        detail = f"{exc.orig}".lower()
        return any(token in detail for token in _INNINGS_UNIQUE_CONSTRAINTS) or (
            "innings" in detail and "unique" in detail
        )

    def _teams_map(self, match_id: int) -> dict[int, Team]:
        team_ids = self._match_repository.participating_team_ids(match_id)
        rows = self._team_repository.get_by_ids(sorted(team_ids))
        return {team.id: team for team in rows}

    def create_innings(
        self,
        *,
        match_id: int,
        batting_team_id: int,
        bowling_team_id: int | None = None,
        target_runs: int | None = None,
    ) -> InningsResult:
        """Create the next innings for an active match and commit once."""
        match = self._active_match(match_id)
        participants = self._match_repository.participating_team_ids(match.id)
        if batting_team_id not in participants:
            raise ValueError("batting team does not participate in this match")
        bowling = bowling_team_id
        if bowling is None:
            remaining = participants - {batting_team_id}
            if len(remaining) != 1:
                raise ValueError("match does not have exactly two participants")
            bowling = remaining.pop()
        if bowling not in participants:
            raise ValueError("bowling team does not participate in this match")
        if bowling == batting_team_id:
            raise ValueError("batting and bowling teams must be different")
        if target_runs is not None and target_runs <= 0:
            raise ValueError("target runs must be positive")

        next_number = self._repository.count_by_match(match.id) + 1
        if next_number > 4:
            raise ValueError("match already has the maximum number of innings")
        if self._repository.get_by_match_and_number(match.id, next_number) is not None:
            raise DuplicateInningsError()

        try:
            innings = self._repository.create(
                match_id=match.id,
                innings_no=next_number,
                batting_team_id=batting_team_id,
                bowling_team_id=bowling,
                target_runs=target_runs,
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if self._is_duplicate_innings_violation(exc):
                raise DuplicateInningsError() from exc
            raise
        return InningsResult(innings=innings, teams=self._teams_map(match.id))

    def list_innings(self, match_id: int) -> InningsListResult:
        """Return the match's innings in innings-number order."""
        self._active_match(match_id)
        return InningsListResult(
            items=self._repository.list_by_match(match_id),
            teams=self._teams_map(match_id),
        )

    def get_innings(self, match_id: int, innings_id: int) -> InningsResult:
        """Return one innings belonging to the match or raise NotFoundError."""
        self._active_match(match_id)
        innings = self._repository.get_by_id_and_match(innings_id, match_id)
        if innings is None:
            raise NotFoundError("innings", innings_id)
        return InningsResult(innings=innings, teams=self._teams_map(match_id))


def build_innings_service(session: Session) -> InningsService:
    """Factory used by FastAPI dependency providers."""
    return InningsService(
        session,
        InningsRepository(session),
        MatchRepository(session),
        TeamRepository(session),
    )
