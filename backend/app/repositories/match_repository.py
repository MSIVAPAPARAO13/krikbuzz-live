"""Match persistence queries.

Soft-delete policy (non-negotiable): normal queries filter
``matches.deleted_at IS NULL``. Historical/admin retrieval must opt in
explicitly with ``include_deleted=True``; no method can physically delete a
match or any match-owned record.
"""

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import Match

DEFAULT_PAGE_SIZE = 50


class MatchRepository:
    """Read-oriented access to the matches table."""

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
