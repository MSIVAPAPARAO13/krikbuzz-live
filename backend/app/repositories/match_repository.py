"""Match persistence queries.

Soft-delete policy (non-negotiable): normal queries filter
``matches.deleted_at IS NULL``. Historical/admin retrieval must opt in
explicitly with ``include_deleted=True``; no method can physically delete a
match or any match-owned record.

Creation staging: ``create`` stages one Match row and both MatchTeam
participation rows on the injected session and flushes, returning the match
with its generated id. It never commits, so the service owns the atomic
transaction; the approved DEFERRABLE INITIALLY DEFERRED membership foreign
keys and the deferred exactly-two / immutability constraint triggers are
validated together at COMMIT, and any failure rolls the whole staging back
with the service.
"""

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models import Match, MatchTeam

DEFAULT_PAGE_SIZE = 50


class MatchRepository:
    """Read-oriented access to the matches table plus atomic match staging."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _base_statement(self, *, include_deleted: bool) -> Select:
        statement = select(Match)
        if not include_deleted:
            statement = statement.where(Match.deleted_at.is_(None))
        return statement

    def get_by_id(
        self, match_id: int, *, include_deleted: bool = False
    ) -> Match | None:
        """Return the active match with the internal id, or None.

        Pass include_deleted=True for explicit historical/admin retrieval.
        """
        statement = self._base_statement(include_deleted=include_deleted).where(
            Match.id == match_id
        )
        return self._session.scalar(statement)

    def get_by_external_code(
        self, external_code: str, *, include_deleted: bool = False
    ) -> Match | None:
        """Return the active match with the external code (e.g. 'demo')."""
        statement = self._base_statement(include_deleted=include_deleted).where(
            Match.external_code == external_code
        )
        return self._session.scalar(statement)

    def list_active(
        self,
        *,
        status: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> list[Match]:
        """Return non-deleted matches, newest start time first."""
        statement = self._base_statement(include_deleted=False).order_by(
            Match.start_at.desc().nullslast(), Match.id.desc()
        )
        if status is not None:
            statement = statement.where(Match.status == status)
        statement = statement.limit(limit).offset(offset)
        return list(self._session.scalars(statement))

    def lock_by_external_code(self, external_code: str) -> Match | None:
        """Lock and return the active match row (SELECT ... FOR UPDATE)."""
        statement = (
            select(Match)
            .where(Match.external_code == external_code, Match.deleted_at.is_(None))
            .with_for_update()
        )
        return self._session.scalar(statement)

    def get_ball_sequence_counter(self, match_id: int) -> int | None:
        """Return the current committed ball_sequence_counter for an active match."""
        statement = select(Match.ball_sequence_counter).where(
            Match.id == match_id,
            Match.deleted_at.is_(None),
        )
        return self._session.scalar(statement)

    def participating_team_ids(self, match_id: int) -> set[int]:
        """Return the team ids participating in the match (membership anchor)."""
        statement = select(MatchTeam.team_id).where(MatchTeam.match_id == match_id)
        return set(self._session.scalars(statement))

    def count_active(self, *, status: str | None = None) -> int:
        """Return the number of non-deleted matches, optionally by status."""
        statement = select(func.count()).select_from(Match).where(
            Match.deleted_at.is_(None)
        )
        if status is not None:
            statement = statement.where(Match.status == status)
        return self._session.scalar(statement)

    def _stage_participation(
        self, match: Match, team_a_id: int, team_b_id: int
    ) -> None:
        """Stage exactly the two approved MatchTeam rows for a new match."""
        self._session.add_all(
            [
                MatchTeam(match_id=match.id, team_id=team_a_id),
                MatchTeam(match_id=match.id, team_id=team_b_id),
            ]
        )

    def create(
        self,
        *,
        external_code: str,
        match_format: str,
        match_status: str,
        team_a_id: int,
        team_b_id: int,
        overs_limit: int,
        venue: str | None = None,
        start_at=None,
    ) -> Match:
        """Stage a match plus both participation rows and flush.

        Transaction boundaries stay with the service: add/flush only, never
        commit or rollback. Physical deletion is intentionally absent, and
        no extra participation rows are staged.
        """
        match = Match(
            external_code=external_code,
            format=match_format,
            status=match_status,
            team_a_id=team_a_id,
            team_b_id=team_b_id,
            overs_limit=overs_limit,
            venue=venue,
            start_at=start_at,
        )
        self._session.add(match)
        self._session.flush()
        self._stage_participation(match, team_a_id, team_b_id)
        self._session.flush()
        return match

    def update(self, match: Match, changes: dict[str, object]) -> Match:
        """Stage permitted attribute changes on an existing match and flush.

        Transaction boundaries stay with the service: setattr/flush only,
        never commit or rollback. The caller (service) has already validated
        and normalized the change set.
        """
        for attribute, value in changes.items():
            setattr(match, attribute, value)
        self._session.flush()
        return match
