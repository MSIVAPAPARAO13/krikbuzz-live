"""Squad service: match-squad business rules and transaction ownership.

Rules (database remains the final protection):
- The match must exist and be active (soft-deleted matches are historical).
- The player must exist; its registered team must participate in the match.
- The selected team must participate in the match and equal the player's
  registered team (the composite foreign keys enforce the same invariants).
- A player can appear at most once per match (``uq_match_players_squad``),
  with the unique constraint translated to DuplicateSquadMemberError under a
  concurrent race.
- Role-in-match values use the approved player-role literal set.
- The schema has no database-level captain/keeper uniqueness; the service
  enforces at most one captain and one wicket keeper per participating team
  per match, excluding the member being updated.
"""

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import MatchPlayer, Player, Team
from app.repositories import (
    MatchPlayerRepository,
    MatchRepository,
    PlayerRepository,
    TeamRepository,
)
from app.services.errors import (
    DuplicateInningsError,
    DuplicateSquadMemberError,
    InvalidSquadAssignmentError,
    NotFoundError,
    SquadLeadershipConflictError,
)
from app.services.match_service import MatchService

_ALLOWED_ROLES = {"batter", "bowler", "all_rounder", "wicket_keeper"}
_SQUAD_UNIQUE_CONSTRAINTS = {"uq_match_players_squad"}


@dataclass(frozen=True)
class SquadMemberResult:
    member: MatchPlayer
    player: Player
    team: Team


@dataclass(frozen=True)
class SquadSnapshot:
    members: list[MatchPlayer]
    players: dict[int, Player]
    teams: dict[int, Team]


class SquadService:
    """Squad use cases coordinating match/player/team repositories."""

    def __init__(
        self,
        session: Session,
        repository: MatchPlayerRepository,
        match_repository: MatchRepository,
        player_repository: PlayerRepository,
        team_repository: TeamRepository,
    ) -> None:
        self._session = session
        self._repository = repository
        self._match_repository = match_repository
        self._player_repository = player_repository
        self._team_repository = team_repository

    def _active_match(self, match_id: int):
        match = self._match_repository.get_by_id(match_id)
        if match is None:
            raise NotFoundError("match", match_id)
        return match

    def _resolve_member_context(
        self, match_id: int, player_id: int, team_id: int | None
    ) -> tuple[Player, int, set[int]]:
        match = self._active_match(match_id)
        player = self._player_repository.get_by_id(player_id)
        if player is None:
            raise NotFoundError("player", player_id)
        participants = self._match_repository.participating_team_ids(match.id)
        selected_team = team_id if team_id is not None else player.team_id
        if selected_team not in participants or selected_team != player.team_id:
            raise InvalidSquadAssignmentError()
        return player, selected_team, participants

    @staticmethod
    def _require_role(role: str | None) -> str | None:
        if role is None:
            return None
        if role not in _ALLOWED_ROLES:
            raise ValueError("squad role is not a supported value")
        return role

    @staticmethod
    def _is_duplicate_squad_violation(exc: IntegrityError) -> bool:
        diagnostic = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diagnostic, "constraint_name", None)
        if constraint_name:
            return constraint_name in _SQUAD_UNIQUE_CONSTRAINTS
        detail = f"{exc.orig}".lower()
        return any(token in detail for token in _SQUAD_UNIQUE_CONSTRAINTS) or (
            "match_players" in detail and "unique" in detail
        )

    def add_squad_member(
        self,
        *,
        match_id: int,
        player_id: int,
        team_id: int | None = None,
        role_in_match: str | None = None,
        is_captain: bool = False,
        is_wicket_keeper: bool = False,
    ) -> SquadMemberResult:
        """Add one player to the match squad and commit exactly once."""
        player, selected_team, _ = self._resolve_member_context(
            match_id, player_id, team_id
        )
        normalized_role = self._require_role(role_in_match)

        if self._repository.get_squad_member(match_id, player_id) is not None:
            raise DuplicateSquadMemberError()
        if is_captain and self._repository.leadership_holder(
            match_id, selected_team, "is_captain"
        ):
            raise SquadLeadershipConflictError()
        if is_wicket_keeper and self._repository.leadership_holder(
            match_id, selected_team, "is_wicket_keeper"
        ):
            raise SquadLeadershipConflictError()

        try:
            member = self._repository.create(
                match_id=match_id,
                team_id=selected_team,
                player_id=player_id,
                role_in_match=normalized_role,
                is_captain=is_captain,
                is_wicket_keeper=is_wicket_keeper,
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if self._is_duplicate_squad_violation(exc):
                raise DuplicateSquadMemberError() from exc
            raise
        return SquadMemberResult(
            member=member,
            player=player,
            team=self._team_repository.get_by_id(selected_team),
        )

    def _snapshot(self, match_id: int, members: list[MatchPlayer]) -> SquadSnapshot:
        player_ids = [member.player_id for member in members]
        team_ids = [member.team_id for member in members]
        players = {
            player.id: player
            for player in self._player_repository.get_by_ids(player_ids)
        }
        teams = {
            team.id: team for team in self._team_repository.get_by_ids(team_ids)
        }
        return SquadSnapshot(members=members, players=players, teams=teams)

    def get_match_squad(self, match_id: int) -> SquadSnapshot:
        """Return the full squad snapshot for an active match."""
        self._active_match(match_id)
        return self._snapshot(
            match_id, self._repository.list_squad(match_id)
        )

    def get_team_squad(self, match_id: int, team_id: int) -> SquadSnapshot:
        """Return one participating team's squad snapshot."""
        self._active_match(match_id)
        participants = self._match_repository.participating_team_ids(match_id)
        if team_id not in participants:
            raise InvalidSquadAssignmentError()
        return self._snapshot(
            match_id, self._repository.list_team_squad(match_id, team_id)
        )

    def get_squad_member(
        self, match_id: int, player_id: int
    ) -> SquadMemberResult:
        """Return one squad member snapshot or raise NotFoundError."""
        self._active_match(match_id)
        member = self._repository.get_squad_member(match_id, player_id)
        if member is None:
            raise NotFoundError("squad member", player_id)
        snapshot = self._snapshot(match_id, [member])
        return SquadMemberResult(
            member=member,
            player=snapshot.players[member.player_id],
            team=snapshot.teams[member.team_id],
        )

    def update_squad_member(
        self, match_id: int, player_id: int, changes: dict[str, object]
    ) -> SquadMemberResult:
        """Partially update permitted squad attributes and commit once."""
        self._active_match(match_id)
        member = self._repository.get_squad_member(match_id, player_id)
        if member is None:
            raise NotFoundError("squad member", player_id)

        staged: dict[str, object] = {}
        for field, value in changes.items():
            if field == "role_in_match":
                staged["role_in_match"] = self._require_role(value)
            elif field in {"is_captain", "is_wicket_keeper"}:
                if not isinstance(value, bool):
                    raise ValueError("leadership flag must be a boolean")
                if value:
                    attribute = field
                    if self._repository.leadership_holder(
                        match_id,
                        member.team_id,
                        attribute,
                        exclude_player_id=player_id,
                    ):
                        raise SquadLeadershipConflictError()
                staged[field] = value
            else:
                raise ValueError("squad update contains an unsupported field")

        try:
            updated = self._repository.update(member, staged)
            self._session.commit()
        except IntegrityError:
            self._session.rollback()
            raise
        snapshot = self._snapshot(match_id, [updated])
        return SquadMemberResult(
            member=updated,
            player=snapshot.players[updated.player_id],
            team=snapshot.teams[updated.team_id],
        )


def build_squad_service(session: Session) -> SquadService:
    """Factory used by FastAPI dependency providers."""
    return SquadService(
        session,
        MatchPlayerRepository(session),
        MatchRepository(session),
        PlayerRepository(session),
        TeamRepository(session),
    )
