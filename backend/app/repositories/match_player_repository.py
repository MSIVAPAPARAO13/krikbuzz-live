"""MatchPlayer (squad) persistence queries.

SQL only: staged creates/updates flush but never commit; no delete methods
exist because squad rows are historical match data protected by RESTRICT
foreign keys and the soft-delete-only match policy.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import MatchPlayer


class MatchPlayerRepository:
    """Read/update access to the match_players table plus squad staging."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_squad_member(self, match_id: int, player_id: int) -> MatchPlayer | None:
        """Return the squad row for a player in a match, or None."""
        statement = select(MatchPlayer).where(
            MatchPlayer.match_id == match_id,
            MatchPlayer.player_id == player_id,
        )
        return self._session.scalar(statement)

    def list_squad(self, match_id: int) -> list[MatchPlayer]:
        """Return the full squad ordered deterministically by player id."""
        statement = (
            select(MatchPlayer)
            .where(MatchPlayer.match_id == match_id)
            .order_by(MatchPlayer.player_id.asc())
        )
        return list(self._session.scalars(statement))

    def list_team_squad(self, match_id: int, team_id: int) -> list[MatchPlayer]:
        """Return one participating team's squad rows, player id ascending."""
        statement = (
            select(MatchPlayer)
            .where(
                MatchPlayer.match_id == match_id,
                MatchPlayer.team_id == team_id,
            )
            .order_by(MatchPlayer.player_id.asc())
        )
        return list(self._session.scalars(statement))

    def leadership_holder(
        self,
        match_id: int,
        team_id: int,
        attribute: str,
        exclude_player_id: int | None = None,
    ) -> MatchPlayer | None:
        """Return an existing captain/keeper holder for a team, if any."""
        column = getattr(MatchPlayer, attribute)
        statement = select(MatchPlayer).where(
            MatchPlayer.match_id == match_id,
            MatchPlayer.team_id == team_id,
            column.is_(True),
        )
        if exclude_player_id is not None:
            statement = statement.where(MatchPlayer.player_id != exclude_player_id)
        return self._session.scalar(statement.limit(1))

    def create(
        self,
        *,
        match_id: int,
        team_id: int,
        player_id: int,
        role_in_match: str | None = None,
        is_captain: bool = False,
        is_wicket_keeper: bool = False,
    ) -> MatchPlayer:
        """Stage a squad row and flush for the generated id."""
        member = MatchPlayer(
            match_id=match_id,
            team_id=team_id,
            player_id=player_id,
            role_in_match=role_in_match,
            is_captain=is_captain,
            is_wicket_keeper=is_wicket_keeper,
        )
        self._session.add(member)
        self._session.flush()
        return member

    def update(self, member: MatchPlayer, changes: dict[str, object]) -> MatchPlayer:
        """Stage permitted squad attribute changes and flush."""
        for attribute, value in changes.items():
            setattr(member, attribute, value)
        self._session.flush()
        return member

    def count(self, match_id: int | None = None) -> int:
        """Return squad-row counts, optionally filtered by match."""
        statement = select(func.count()).select_from(MatchPlayer)
        if match_id is not None:
            statement = statement.where(MatchPlayer.match_id == match_id)
        return self._session.scalar(statement)
