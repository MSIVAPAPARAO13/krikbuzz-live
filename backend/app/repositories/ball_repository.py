"""Ball (delivery event log) persistence queries.

Sequence allocation:
  Every ``create`` call holds a row-level lock on ``matches``
  (SELECT ... FOR UPDATE) so concurrent requests cannot race on
  ``ball_sequence_counter``.  The lock is released on COMMIT/ROLLBACK
  of the caller's transaction, which the service owns.

Delivery ordinal allocation:
  ``next_delivery_ordinal`` returns the next attempted-delivery number within
  an over for the current innings (count of existing delivery rows + 1).  The
  unique constraint (innings_id, over_number, delivery_number_in_over) catches
  any race before it corrupts data.

No delete methods – balls are immutable event history.
"""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Ball, Innings, Match


class BallRepository:
    """Read/write access to the balls table."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # sequence helpers
    # ------------------------------------------------------------------
    def lock_match_and_allocate_sequence(self, match: Match) -> int:
        """Lock the match row and return the next sequence number.

        Must be called inside the same transaction as ``create``.
        """
        # Re-fetch with an advisory row lock so concurrent insertions
        # serialise on this single hot row.
        locked = self._session.scalar(
            select(Match).where(Match.id == match.id).with_for_update()
        )
        next_seq = locked.ball_sequence_counter + 1
        locked.ball_sequence_counter = next_seq
        self._session.flush()
        return next_seq

    def next_delivery_ordinal(
        self, innings_id: int, over_number: int
    ) -> int:
        """Return the next delivery ordinal within an over (1-based)."""
        existing = self._session.scalar(
            select(func.count())
            .select_from(Ball)
            .where(
                Ball.innings_id == innings_id,
                Ball.over_number == over_number,
                Ball.is_delivery.is_(True),
            )
        )
        return (existing or 0) + 1

    def legal_balls_in_innings(self, innings_id: int) -> int:
        """Count legal deliveries already recorded for an innings."""
        return self._session.scalar(
            select(func.count())
            .select_from(Ball)
            .where(Ball.innings_id == innings_id, Ball.is_legal.is_(True))
        ) or 0

    def has_delivery_in_over(self, innings_id: int, over_number: int) -> bool:
        """Return True once at least one delivery (including wide/no-ball) exists in over."""
        existing = self._session.scalar(
            select(Ball.id)
            .where(
                Ball.innings_id == innings_id,
                Ball.over_number == over_number,
                Ball.is_delivery.is_(True),
            )
            .limit(1)
        )
        return existing is not None

    def over_aggregate(self, innings_id: int, over_number: int) -> dict[str, int]:
        """Return batting-team runs and legal balls for one over.

        Matches scoreboard semantics: delivery total_runs + batting-side
        penalties count toward runs; fielding-side penalties do not; penalty
        events never count as legal balls.
        """
        row = self._session.execute(
            text(
                "SELECT "
                "  COALESCE(SUM(CASE WHEN b.is_delivery THEN b.total_runs ELSE 0 END), 0) AS delivery_runs, "
                "  COALESCE(SUM(CASE WHEN NOT b.is_delivery "
                "              AND b.scoring_team_id = i.batting_team_id "
                "              THEN b.extras_penalty ELSE 0 END), 0) AS batting_side_penalties, "
                "  COALESCE(SUM(CASE WHEN b.is_legal THEN 1 ELSE 0 END), 0) AS legal_balls, "
                "  COALESCE(SUM(CASE WHEN b.is_delivery THEN 1 ELSE 0 END), 0) AS delivery_count "
                "FROM balls b "
                "JOIN innings i ON i.id = b.innings_id "
                "WHERE b.innings_id = :iid AND b.over_number = :over"
            ),
            {"iid": innings_id, "over": over_number},
        ).mappings().one()
        runs = int(row["delivery_runs"]) + int(row["batting_side_penalties"])
        return {
            "runs": runs,
            "legal_balls": int(row["legal_balls"]),
            "delivery_count": int(row["delivery_count"]),
        }

    # ------------------------------------------------------------------
    # read helpers
    # ------------------------------------------------------------------
    def list_since(self, match_id: int, since_seq: int) -> list[Ball]:
        """Return events with sequence_no > since_seq, ascending."""
        return list(
            self._session.scalars(
                select(Ball)
                .where(Ball.match_id == match_id, Ball.sequence_no > since_seq)
                .order_by(Ball.sequence_no.asc())
            )
        )

    def get_by_match_and_sequence(
        self, match_id: int, sequence_no: int
    ) -> Ball | None:
        """Return one ball event by (match_id, sequence_no)."""
        return self._session.scalar(
            select(Ball).where(
                Ball.match_id == match_id, Ball.sequence_no == sequence_no
            )
        )

    def recent_deliveries_in_innings(
        self,
        innings_id: int,
        *,
        before_seq: int | None = None,
        limit: int = 5,
    ) -> list[Ball]:
        """Return most recent deliveries in an innings (oldest-to-newest)."""
        stmt = select(Ball).where(
            Ball.innings_id == innings_id,
            Ball.is_delivery.is_(True),
        )
        if before_seq is not None:
            stmt = stmt.where(Ball.sequence_no < before_seq)
        rows = list(
            self._session.scalars(
                stmt.order_by(Ball.sequence_no.desc()).limit(limit)
            )
        )
        rows.reverse()
        return rows

    def boundary_counts_by_innings(self, innings_id: int) -> dict[str, int]:
        """Count fours and sixes scored off the bat in one innings."""
        row = self._session.execute(
            text(
                "SELECT "
                "  COALESCE(SUM(CASE WHEN is_delivery AND runs_batter = 4 THEN 1 ELSE 0 END), 0) AS fours, "
                "  COALESCE(SUM(CASE WHEN is_delivery AND runs_batter = 6 THEN 1 ELSE 0 END), 0) AS sixes "
                "FROM balls WHERE innings_id = :iid"
            ),
            {"iid": innings_id},
        ).mappings().one()
        return {"fours": int(row["fours"]), "sixes": int(row["sixes"])}

    def bowler_wickets(self, innings_id: int) -> dict[int, int]:
        """Return bowler-credited wickets per bowler_id (excludes run_out/retired)."""
        rows = self._session.execute(
            text(
                "SELECT bowler_id, COUNT(*) AS wickets "
                "FROM balls "
                "WHERE innings_id = :iid AND is_delivery AND dismissed "
                "  AND wicket_type IN ('bowled', 'caught', 'caught_behind', 'lbw', 'stumped', 'hit_wicket') "
                "GROUP BY bowler_id"
            ),
            {"iid": innings_id},
        ).mappings().all()
        return {int(r["bowler_id"]): int(r["wickets"]) for r in rows}

    def list_since_with_innings(
        self,
        match_id: int,
        since_seq: int,
        max_seq: int | None = None,
    ) -> list[tuple[Ball, int]]:
        """Return (Ball, innings_no) pairs with sequence_no > since_seq (and <= max_seq) in one query."""
        stmt = (
            select(Ball, Innings.innings_no)
            .join(
                Innings,
                (Ball.innings_id == Innings.id) & (Ball.match_id == Innings.match_id),
            )
            .where(Ball.match_id == match_id, Ball.sequence_no > since_seq)
        )
        if max_seq is not None:
            stmt = stmt.where(Ball.sequence_no <= max_seq)
        rows = self._session.execute(stmt.order_by(Ball.sequence_no.asc())).all()
        return [(ball, int(innings_no)) for ball, innings_no in rows]

    def innings_aggregate(self, innings_id: int) -> dict:
        """Single aggregate query for scoreboard totals.

        Penalty runs attributed to the batting-side team (scoring_team_id =
        innings.batting_team_id) contribute to the innings total and batting-
        side extras.penalties; fielding-side penalties (scoring_team_id =
        innings.bowling_team_id) are tracked separately in
        ``fielding_side_penalties`` and excluded from the batting total.
        """
        row = self._session.execute(
            text(
                "SELECT "
                "  COALESCE(SUM(CASE WHEN b.is_delivery THEN b.total_runs ELSE 0 END), 0) AS delivery_runs, "
                "  COALESCE(SUM(CASE WHEN NOT b.is_delivery "
                "              AND b.scoring_team_id = i.batting_team_id "
                "              THEN b.extras_penalty ELSE 0 END), 0) AS batting_side_penalties, "
                "  COALESCE(SUM(CASE WHEN NOT b.is_delivery "
                "              AND b.scoring_team_id = i.bowling_team_id "
                "              THEN b.extras_penalty ELSE 0 END), 0) AS fielding_side_penalties, "
                "  COALESCE(SUM(CASE WHEN b.dismissed THEN 1 ELSE 0 END), 0) AS wickets, "
                "  COALESCE(SUM(CASE WHEN b.is_legal THEN 1 ELSE 0 END), 0) AS legal_balls, "
                "  COALESCE(SUM(CASE WHEN b.is_delivery THEN b.extras_wides ELSE 0 END), 0) AS wides, "
                "  COALESCE(SUM(CASE WHEN b.is_delivery THEN b.extras_noballs ELSE 0 END), 0) AS noballs, "
                "  COALESCE(SUM(CASE WHEN b.is_delivery THEN b.extras_byes ELSE 0 END), 0) AS byes, "
                "  COALESCE(SUM(CASE WHEN b.is_delivery THEN b.extras_leg_byes ELSE 0 END), 0) AS leg_byes "
                "FROM balls b "
                "JOIN innings i ON i.id = b.innings_id "
                "WHERE b.innings_id = :iid"
            ),
            {"iid": innings_id},
        ).mappings().one()
        d = dict(row)
        batting_penalties = int(d["batting_side_penalties"])
        fielding_penalties = int(d["fielding_side_penalties"])
        # Batting-side innings total = delivery runs + batting-side penalties.
        d["runs"] = int(d["delivery_runs"]) + batting_penalties
        # ExtrasTotals.penalties reports batting-side penalties only so extras
        # match the batting innings score; fielding-side credits stay separate.
        d["penalties"] = batting_penalties
        d["fielding_side_penalties"] = fielding_penalties
        return d

    def batter_stats(self, innings_id: int) -> list[dict]:
        """Per-batter aggregate using player_out_id across the innings.

        Using ``BOOL_OR(dismissed)`` grouped by ``batter_id`` fails in two
        ways: it falsely marks a striker out on a non-striker run-out, and
        it fails to mark a non-striker out when dismissed while off strike.
        Comparing ``player_out_id`` against each batter across all dismissed
        deliveries in the innings handles striker dismissals, non-striker
        run-outs (even with 0 balls faced), retired hurt (``dismissed=false``),
        and retired out (``dismissed=true``) accurately.
        """
        rows = self._session.execute(
            text(
                "WITH batting AS ("
                "  SELECT batter_id AS player_id, "
                "    SUM(runs_batter) AS runs, "
                "    COUNT(*) FILTER (WHERE batter_faced) AS balls_faced "
                "  FROM balls WHERE innings_id = :iid AND is_delivery "
                "  GROUP BY batter_id"
                "), "
                "dismissals AS ("
                "  SELECT DISTINCT player_out_id AS player_id "
                "  FROM balls "
                "  WHERE innings_id = :iid AND is_delivery "
                "    AND dismissed AND player_out_id IS NOT NULL"
                ") "
                "SELECT COALESCE(b.player_id, d.player_id) AS player_id, "
                "  COALESCE(b.runs, 0) AS runs, "
                "  COALESCE(b.balls_faced, 0) AS balls_faced, "
                "  (d.player_id IS NOT NULL) AS is_out "
                "FROM batting b "
                "FULL OUTER JOIN dismissals d ON b.player_id = d.player_id "
                "ORDER BY player_id"
            ),
            {"iid": innings_id},
        ).mappings().all()
        return [dict(r) for r in rows]

    def bowler_stats(self, innings_id: int) -> list[dict]:
        """Per-bowler aggregate for the innings."""
        rows = self._session.execute(
            text(
                "SELECT bowler_id as player_id, "
                "  COUNT(*) FILTER (WHERE is_legal) as balls, "
                "  SUM(total_runs - extras_byes - extras_leg_byes - extras_penalty) as runs_conceded "
                "FROM balls WHERE innings_id = :iid AND is_delivery "
                "GROUP BY bowler_id ORDER BY bowler_id"
            ),
            {"iid": innings_id},
        ).mappings().all()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # write
    # ------------------------------------------------------------------
    def create(self, **kwargs) -> Ball:
        """Stage a ball row and flush; never commits."""
        ball = Ball(**kwargs)
        self._session.add(ball)
        self._session.flush()
        # Refresh to populate server-generated columns (is_legal,
        # batter_faced, total_runs, dismissed).
        self._session.refresh(ball)
        return ball
