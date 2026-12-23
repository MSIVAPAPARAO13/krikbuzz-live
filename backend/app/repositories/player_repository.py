"""Player persistence queries.

Repositories own SQL only: they accept an injected Session, return model
objects or scalars, never commit/roll back, and never touch HTTP concerns.

Model facts respected here:
- A Player row is globally registered reference data owned by exactly one
  team (``players.team_id``), not match-scoped identity.
- The approved uniqueness rule is ``(team_id, name)`` (constraint
  ``uq_players_team_name``); identical names may exist across different
  teams, so duplicate probing is team-scoped.
- MatchPlayer is a separate historical squad row; this repository never
  reads or writes it. No delete methods exist.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Player

DEFAULT_PAGE_SIZE = 50


class PlayerRepository:
    """Read-oriented access to the players table plus reference-data creation."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, player_id: int) -> Player | None:
        """Return the player with the internal id, or None."""
        return self._session.get(Player, player_id)

    def get_by_team_and_name(self, team_id: int, name: str) -> Player | None:
        """Return the player for a team-scoped exact name, or None."""
        statement = select(Player).where(
            Player.team_id == team_id, Player.name == name
        )
        return self._session.scalar(statement)

    def list_players(
        self,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        team_id: int | None = None,
    ) -> list[Player]:
        """Return players ordered by ascending id, optionally team-filtered."""
        statement = select(Player)
        if team_id is not None:
            statement = statement.where(Player.team_id == team_id)
        statement = statement.order_by(Player.id.asc()).limit(limit).offset(offset)
        return list(self._session.scalars(statement))

    def create(
        self,
        *,
        team_id: int,
        name: str,
        role: str | None = None,
        batting_style: str | None = None,
        bowling_style: str | None = None,
    ) -> Player:
        """Stage a new player and flush to obtain the generated id.

        Transaction boundaries stay with the service: add/flush only, never
        commit or rollback. Physical deletion is intentionally absent.
        """
        player = Player(
            team_id=team_id,
            name=name,
            role=role,
            batting_style=batting_style,
            bowling_style=bowling_style,
        )
        self._session.add(player)
        self._session.flush()
        return player

    def get_by_ids(self, player_ids: list[int]) -> list[Player]:
        """Return the players for the given internal ids in one batch query."""
        if not player_ids:
            return []
        statement = select(Player).where(Player.id.in_(set(player_ids)))
        return list(self._session.scalars(statement))

    def count(self, team_id: int | None = None) -> int:
        """Return the total number of players, optionally team-filtered."""
        statement = select(func.count()).select_from(Player)
        if team_id is not None:
            statement = statement.where(Player.team_id == team_id)
        return self._session.scalar(statement)
