"""Prediction submission, over settlement, and live leaderboard service.

Concurrency & consistency rules:
- Prediction submission acquires ``SELECT ... FOR UPDATE`` on the target
  ``matches`` row (the same row lock used by ``BallRepository``) so
  first-delivery locking and prediction submission strictly serialize.
- Over settlement locks unsettled prediction rows (``status <> 'scored'``)
  with ``FOR UPDATE`` in a separate transaction after ball commit, ensuring
  idempotency and preserving committed deliveries even if settlement fails.
- Redis Pub/Sub events (``prediction_settled``, ``leaderboard_update``) are
  published strictly after the settlement transaction commits; Redis failures
  never roll back or invalidate stored predictions/points.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Innings, Match, Prediction
from app.repositories import (
    BallRepository,
    InningsRepository,
    MatchRepository,
    PredictionRepository,
)
from app.schemas.common import PaginationMeta
from app.schemas.leaderboard import LeaderboardEntry, LeaderboardResponse
from app.schemas.prediction import (
    PredictionListResponse,
    PredictionPublic,
    from_db_bucket,
    to_db_bucket,
)
from app.services.errors import DuplicatePredictionError, NotFoundError

logger = logging.getLogger(__name__)

_PREDICTION_UNIQUE_CONSTRAINTS = {"uq_predictions_user_innings_over"}
DEFAULT_LEADERBOARD_PAGE_SIZE = 20
MAX_LEADERBOARD_PAGE_SIZE = 100


def runs_to_db_bucket(runs: int) -> int:
    """Map batting-team runs in an over to stored bucket (1=0-5, 2=6-10, 3=11+)."""
    if runs <= 5:
        return 1
    if runs <= 10:
        return 2
    return 3


def calculate_prediction_points(predicted_bucket: int, actual_bucket: int) -> int:
    """Award 10 points for exact match, 3 for adjacent bucket, 0 otherwise."""
    if predicted_bucket == actual_bucket:
        return 10
    if abs(predicted_bucket - actual_bucket) == 1:
        return 3
    return 0


class PredictionService:
    """Prediction submission, idempotent settlement, and leaderboard reading."""

    def __init__(
        self,
        session: Session,
        prediction_repository: PredictionRepository,
        match_repository: MatchRepository,
        innings_repository: InningsRepository,
        ball_repository: BallRepository,
        publisher: Optional[Callable[[str, dict[str, Any]], bool]] = None,
    ) -> None:
        self._session = session
        self._predictions = prediction_repository
        self._matches = match_repository
        self._innings = innings_repository
        self._balls = ball_repository
        self._publisher = publisher

    @staticmethod
    def _is_duplicate_prediction_violation(exc: IntegrityError) -> bool:
        diagnostic = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diagnostic, "constraint_name", None)
        if constraint_name:
            return constraint_name in _PREDICTION_UNIQUE_CONSTRAINTS
        detail = f"{exc.orig}".lower()
        return any(token in detail for token in _PREDICTION_UNIQUE_CONSTRAINTS) or (
            "predictions" in detail and "unique" in detail
        )

    @staticmethod
    def _to_public(prediction: Prediction, innings_no: int) -> PredictionPublic:
        return PredictionPublic(
            innings=innings_no,
            over=prediction.over_number,
            bucket=from_db_bucket(prediction.bucket),
            status=prediction.status,
            points=prediction.points_awarded,
            actual_bucket=(
                from_db_bucket(prediction.actual_bucket)
                if prediction.actual_bucket is not None
                else None
            ),
        )

    def submit_prediction(
        self,
        *,
        user_id: int,
        external_code: str,
        innings_no: int,
        over_number: int,
        bucket: str,
    ) -> PredictionPublic:
        """Validate and persist a fan's prediction under the match row lock."""
        bucket_int = to_db_bucket(bucket)
        if over_number < 1:
            raise ValueError("over number must be positive")

        try:
            # Step 1 & 2: Begin transaction and lock the match row (same lock as ScoringService).
            match = self._matches.lock_by_external_code(external_code)
            if match is None:
                raise NotFoundError("match", external_code)
            if match.status in {"completed", "abandoned"}:
                raise ValueError("match is not active for predictions")

            # Step 3: Reload and validate the active innings and over state.
            innings = self._innings.get_by_match_and_number(match.id, innings_no)
            if innings is None:
                raise ValueError("innings does not exist for this match")
            if innings.status != "in_progress":
                raise ValueError("innings is already completed")

            if match.format != "TEST" and over_number > match.overs_limit:
                raise ValueError("over exceeds match overs limit")

            legal_so_far = self._balls.legal_balls_in_innings(innings.id)
            current_over = legal_so_far // 6 + 1
            current_over_started = self._balls.has_delivery_in_over(
                innings.id, current_over
            )
            next_eligible_over = (
                current_over + 1 if current_over_started else current_over
            )

            if match.format != "TEST" and next_eligible_over > match.overs_limit:
                raise ValueError("no remaining eligible overs in this innings")

            # Step 4: Verify target over is the next eligible over and has not started.
            if over_number < next_eligible_over:
                if over_number == current_over and current_over_started:
                    raise ValueError(f"over {over_number} has already started")
                raise ValueError(
                    f"over {over_number} is no longer eligible; next eligible over is {next_eligible_over}"
                )
            if over_number > next_eligible_over:
                raise ValueError(
                    f"only the next eligible over ({next_eligible_over}) can be predicted"
                )

            # Step 5: Verify no duplicate prediction for (user, innings, over).
            existing = self._predictions.get_by_user_innings_over(
                user_id, innings.id, over_number
            )
            if existing is not None:
                raise DuplicatePredictionError()

            # Step 6: Insert and commit.
            prediction = self._predictions.create(
                user_id=user_id,
                match_id=match.id,
                innings_id=innings.id,
                over_number=over_number,
                bucket=bucket_int,
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            if self._is_duplicate_prediction_violation(exc):
                raise DuplicatePredictionError() from exc
            raise
        except Exception:
            self._session.rollback()
            raise

        return self._to_public(prediction, innings.innings_no)

    def _publish_settlement_events(
        self,
        match: Match,
        innings: Innings,
        over_number: int,
        actual_runs: int,
        actual_bucket: int,
        settled: list[Prediction],
    ) -> None:
        """Broadcast post-commit prediction_settled and leaderboard_update events."""
        if self._publisher is None or not match.external_code or not settled:
            return
        actual_label = from_db_bucket(actual_bucket)
        settled_payload = {
            "type": "prediction_settled",
            "match_id": match.external_code,
            "innings": innings.innings_no,
            "over": over_number,
            "actual_runs": actual_runs,
            "actual_bucket": actual_label,
            "settled_count": len(settled),
            "results": [
                {
                    "user_id": pred.user_id,
                    "bucket": from_db_bucket(pred.bucket),
                    "actual_bucket": actual_label,
                    "points": pred.points_awarded,
                    "status": pred.status,
                }
                for pred in settled
            ],
        }
        try:
            self._publisher(match.external_code, settled_payload)
        except Exception as exc:
            logger.warning(
                "Prediction settlement publish failed for match '%s' over=%d (%s).",
                match.external_code,
                over_number,
                type(exc).__name__,
            )

        try:
            board = self.get_leaderboard(
                match.external_code, limit=DEFAULT_LEADERBOARD_PAGE_SIZE, offset=0
            )
            leaderboard_payload = {
                "type": "leaderboard_update",
                "match_id": match.external_code,
                "innings": innings.innings_no,
                "over": over_number,
                "entries": [entry.model_dump() for entry in board.entries],
            }
            self._publisher(match.external_code, leaderboard_payload)
        except Exception as exc:
            logger.warning(
                "Leaderboard update publish failed for match '%s' over=%d (%s).",
                match.external_code,
                over_number,
                type(exc).__name__,
            )

    def settle_over(
        self, match: Match, innings: Innings, over_number: int
    ) -> list[Prediction]:
        """Idempotently settle predictions for one completed over (or ended innings)."""
        agg = self._balls.over_aggregate(innings.id, over_number)
        is_over_complete = agg["legal_balls"] >= 6
        is_ended_partial_over = (
            innings.status == "completed" and agg["delivery_count"] > 0
        )
        if not (is_over_complete or is_ended_partial_over):
            return []

        try:
            unsettled = self._predictions.lock_unsettled_for_over(
                innings.id, over_number
            )
            if not unsettled:
                self._session.commit()
                return []

            actual_runs = int(agg["runs"])
            actual_bucket = runs_to_db_bucket(actual_runs)
            now = datetime.now(timezone.utc)
            for pred in unsettled:
                pred.actual_bucket = actual_bucket
                pred.points_awarded = calculate_prediction_points(
                    pred.bucket, actual_bucket
                )
                pred.status = "scored"
                pred.scored_at = now
                if pred.locked_at is None:
                    pred.locked_at = now

            self._session.commit()
        except Exception:
            self._session.rollback()
            raise

        self._publish_settlement_events(
            match, innings, over_number, actual_runs, actual_bucket, unsettled
        )
        return unsettled

    def settle_pending_overs_for_innings(
        self, match: Match, innings: Innings
    ) -> list[Prediction]:
        """Settle all eligible unsettled overs in ``innings`` (supports recovery)."""
        pending_overs = self._predictions.unsettled_overs_for_innings(innings.id)
        all_settled: list[Prediction] = []
        for over_no in pending_overs:
            all_settled.extend(self.settle_over(match, innings, over_no))
        return all_settled

    def settle_pending_for_match(self, match_id: int) -> list[Prediction]:
        """Retry/settle any eligible unsettled overs across all innings of a match."""
        match = self._matches.get_by_id(match_id)
        if match is None:
            raise NotFoundError("match", match_id)
        all_settled: list[Prediction] = []
        for innings in self._innings.list_by_match(match.id):
            all_settled.extend(self.settle_pending_overs_for_innings(match, innings))
        return all_settled

    def get_leaderboard(
        self,
        external_code: str,
        *,
        limit: int = DEFAULT_LEADERBOARD_PAGE_SIZE,
        offset: int = 0,
    ) -> LeaderboardResponse:
        """Return ranked leaderboard entries from committed prediction scores."""
        if not isinstance(limit, int) or limit < 1 or limit > MAX_LEADERBOARD_PAGE_SIZE:
            raise ValueError("leaderboard limit must be between 1 and 100")
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("leaderboard offset must be zero or greater")

        match = self._matches.get_by_external_code(external_code)
        if match is None:
            raise NotFoundError("match", external_code)

        rows, total = self._predictions.leaderboard(
            match.id, limit=limit, offset=offset
        )
        entries = [
            LeaderboardEntry(
                rank=int(row["rank"]),
                user_id=int(row["user_id"]),
                display_name=row["display_name"],
                points=int(row["points"]),
                exact_hits=int(row["exact_hits"]),
                adjacent_hits=int(row["adjacent_hits"]),
                total_predictions=int(row["total_predictions"]),
            )
            for row in rows
        ]
        return LeaderboardResponse(
            entries=entries,
            meta=PaginationMeta(
                page=offset // limit + 1,
                page_size=limit,
                total=total,
            ),
        )

    def get_user_predictions(
        self, *, user_id: int, external_code: str
    ) -> PredictionListResponse:
        """Return all predictions submitted by ``user_id`` for active match ``external_code``."""
        match = self._matches.get_by_external_code(external_code)
        if match is None:
            raise NotFoundError("match", external_code)
        rows = self._predictions.list_by_user_and_match(user_id, match.id)
        return PredictionListResponse(
            predictions=[self._to_public(pred, inn_no) for pred, inn_no in rows]
        )


def build_prediction_service(
    session: Session,
    publisher: Optional[Callable[[str, dict[str, Any]], bool]] = None,
) -> PredictionService:
    if publisher is None:
        from app.services.realtime import sync_ball_publisher

        publisher = sync_ball_publisher.publish
    return PredictionService(
        session=session,
        prediction_repository=PredictionRepository(session),
        match_repository=MatchRepository(session),
        innings_repository=InningsRepository(session),
        ball_repository=BallRepository(session),
        publisher=publisher,
    )
