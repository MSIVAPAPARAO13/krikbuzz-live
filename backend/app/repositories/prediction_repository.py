"""Prediction persistence queries and leaderboard aggregation.

Concurrency contract:
- ``lock_open_for_over`` runs inside the first-delivery transaction (holding
  the match row lock) to transition open predictions to 'locked'.
- ``lock_unsettled_for_over`` acquires FOR UPDATE on unsettled rows
  (using ``ix_predictions_scoring``) so settlement is idempotent under
  concurrent calls.
- No delete methods exist: predictions are historical records.
"""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Innings, Prediction


class PredictionRepository:
    """Read/write/settlement access to the predictions table."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_user_innings_over(
        self, user_id: int, innings_id: int, over_number: int
    ) -> Prediction | None:
        statement = select(Prediction).where(
            Prediction.user_id == user_id,
            Prediction.innings_id == innings_id,
            Prediction.over_number == over_number,
        )
        return self._session.scalar(statement)

    def list_by_user_and_match(
        self, user_id: int, match_id: int
    ) -> list[tuple[Prediction, int]]:
        """Fetch all predictions for one fan in one match with innings_no in a single JOIN."""
        statement = (
            select(Prediction, Innings.innings_no)
            .join(Innings, Prediction.innings_id == Innings.id)
            .where(
                Prediction.user_id == user_id,
                Prediction.match_id == match_id,
            )
            .order_by(Innings.innings_no.asc(), Prediction.over_number.asc())
        )
        return list(self._session.execute(statement).all())

    def create(
        self,
        *,
        user_id: int,
        match_id: int,
        innings_id: int,
        over_number: int,
        bucket: int,
    ) -> Prediction:
        """Stage a new 'open' prediction and flush; never commits."""
        prediction = Prediction(
            user_id=user_id,
            match_id=match_id,
            innings_id=innings_id,
            over_number=over_number,
            bucket=bucket,
            status="open",
            points_awarded=0,
        )
        self._session.add(prediction)
        self._session.flush()
        self._session.refresh(prediction)
        return prediction

    def lock_open_for_over(self, innings_id: int, over_number: int) -> int:
        """Flip open predictions for (innings_id, over_number) to 'locked'."""
        result = self._session.execute(
            text(
                "UPDATE predictions "
                "SET status = 'locked', locked_at = COALESCE(locked_at, now()) "
                "WHERE innings_id = :iid AND over_number = :over AND status = 'open'"
            ),
            {"iid": innings_id, "over": over_number},
        )
        return int(result.rowcount or 0)

    def unsettled_overs_for_innings(self, innings_id: int) -> list[int]:
        """Return distinct over numbers in an innings with status <> 'scored'."""
        rows = self._session.scalars(
            select(Prediction.over_number)
            .where(
                Prediction.innings_id == innings_id,
                Prediction.status != "scored",
            )
            .distinct()
            .order_by(Prediction.over_number.asc())
        )
        return list(rows)

    def lock_unsettled_for_over(
        self, innings_id: int, over_number: int
    ) -> list[Prediction]:
        """Lock and return all unsettled predictions for (innings_id, over_number)."""
        statement = (
            select(Prediction)
            .where(
                Prediction.innings_id == innings_id,
                Prediction.over_number == over_number,
                Prediction.status != "scored",
            )
            .order_by(Prediction.id.asc())
            .with_for_update()
        )
        return list(self._session.scalars(statement))

    def leaderboard(
        self,
        match_id: int,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        """Return ranked leaderboard rows for ``match_id`` plus total user count.

        Tie-breaking order is deterministic: points DESC, exact_hits DESC,
        adjacent_hits DESC, user_id ASC. Tied total points share the same
        competition rank (RANK() OVER (ORDER BY points DESC)).
        Never selects email or password fields.
        """
        total = self._session.scalar(
            select(func.count(func.distinct(Prediction.user_id))).where(
                Prediction.match_id == match_id
            )
        ) or 0
        if total == 0:
            return [], 0

        rows = self._session.execute(
            text(
                "WITH per_user AS ("
                "  SELECT "
                "    p.user_id, "
                "    u.display_name, "
                "    COALESCE(SUM(CASE WHEN p.status = 'scored' THEN p.points_awarded ELSE 0 END), 0) AS points, "
                "    COUNT(*) FILTER (WHERE p.status = 'scored' AND p.points_awarded = 10) AS exact_hits, "
                "    COUNT(*) FILTER (WHERE p.status = 'scored' AND p.points_awarded = 3) AS adjacent_hits, "
                "    COUNT(*) AS total_predictions "
                "  FROM predictions p "
                "  JOIN users u ON u.id = p.user_id "
                "  WHERE p.match_id = :mid "
                "  GROUP BY p.user_id, u.display_name"
                "), "
                "ranked AS ("
                "  SELECT "
                "    RANK() OVER (ORDER BY points DESC) AS rank, "
                "    user_id, "
                "    display_name, "
                "    points, "
                "    exact_hits, "
                "    adjacent_hits, "
                "    total_predictions "
                "  FROM per_user"
                ") "
                "SELECT rank, user_id, display_name, points, exact_hits, adjacent_hits, total_predictions "
                "FROM ranked "
                "ORDER BY points DESC, exact_hits DESC, adjacent_hits DESC, user_id ASC "
                "LIMIT :lim OFFSET :off"
            ),
            {"mid": match_id, "lim": limit, "off": offset},
        ).mappings().all()
        return [dict(r) for r in rows], int(total)
