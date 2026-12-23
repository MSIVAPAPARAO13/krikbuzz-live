"""Team persistence queries.

Repositories own SQL only: they accept an injected Session, return model
objects or scalars, and never commit, roll back or touch HTTP concerns.
Team uniqueness is enforced exactly as the approved schema defines it:
plain unique constraints on ``teams.name`` and ``teams.short_name``
(``uq_teams_name`` / ``uq_teams_short_name``), so lookups compare the
stored values as-is with no invented case-insensitive behaviour. No delete
methods exist: teams are reference data with historical relationships to
players, matches and squads.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Team

DEFAULT_PAGE_SIZE = 50


class TeamRepository:
    """Read-oriented access to the teams table plus reference-data creation."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, team_id: int) -> Team | None:
        """Return the team with the internal id, or None."""
        return self._session.get(Team, team_id)

    def get_by_ids(self, team_ids: list[int]) -> list[Team]:
        """Return the teams for the given internal ids in one batch query."""
        if not team_ids:
            return []
        statement = select(Team).where(Team.id.in_(set(team_ids)))
        return list(self._session.scalars(statement))

    def get_by_name(self, name: str) -> Team | None:
        """Return the team whose name matches exactly, or None."""
        statement = select(Team).where(Team.name == name)
        return self._session.scalar(statement)

    def get_by_short_name(self, short_name: str) -> Team | None:
        """Return the team whose short name matches exactly, or None."""
        statement = select(Team).where(Team.short_name == short_name)
        return self._session.scalar(statement)

    def list_teams(
        self, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0
    ) -> list[Team]:
        """Return teams ordered deterministically by ascending id."""
        statement = (
            select(Team).order_by(Team.id.asc()).limit(limit).offset(offset)
        )
        return list(self._session.scalars(statement))

    def create(self, *, name: str, short_name: str) -> Team:
        """Stage a new team and flush to obtain the generated id.

        Transaction boundaries stay with the service: this method only
        add/flushes and never commits or rolls back. Physical deletion is
        intentionally absent.
        """
        team = Team(name=name, short_name=short_name)
        self._session.add(team)
        self._session.flush()
        return team

    def count(self) -> int:
        """Return the total number of teams."""
        return self._session.scalar(select(func.count()).select_from(Team))
