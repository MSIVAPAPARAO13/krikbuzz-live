"""Innings persistence queries.

SQL only: staged creates flush but never commit; innings are historical
match-owned rows, so no delete or update methods exist beyond what later
approved phases require.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Innings


class InningsRepository:
    """Read access to the innings table plus innings staging."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id_and_match(
        self, innings_id: int, match_id: int
    ) -> Innings | None:
        """Return the innings only when it belongs to the given match."""
        statement = select(Innings).where(
            Innings.id == innings_id, Innings.match_id == match_id
        )
        return self._session.scalar(statement)

    def get_by_match_and_number(
        self, match_id: int, innings_no: int
    ) -> Innings | None:
        statement = select(Innings).where(
            Innings.match_id == match_id, Innings.innings_no == innings_no
        )
        return self._session.scalar(statement)

    def list_by_match(self, match_id: int) -> list[Innings]:
        """Return the match's innings ordered by innings number ascending."""
        statement = (
            select(Innings)
            .where(Innings.match_id == match_id)
            .order_by(Innings.innings_no.asc())
        )
        return list(self._session.scalars(statement))

    def count_by_match(self, match_id: int) -> int:
        statement = (
            select(func.count())
            .select_from(Innings)
            .where(Innings.match_id == match_id)
        )
        return self._session.scalar(statement)

    def create(
        self,
        *,
        match_id: int,
        innings_no: int,
        batting_team_id: int,
        bowling_team_id: int,
        target_runs: int | None = None,
        status: str = "in_progress",
    ) -> Innings:
        """Stage an innings row and flush for the generated id."""
        innings = Innings(
            match_id=match_id,
            innings_no=innings_no,
            batting_team_id=batting_team_id,
            bowling_team_id=bowling_team_id,
            target_runs=target_runs,
            status=status,
        )
        self._session.add(innings)
        self._session.flush()
        return innings
