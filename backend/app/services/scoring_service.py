"""Cricket scoring engine: delivery validation, sequence management,
scoreboard calculation and innings-state detection.

All writes go through BallRepository; the service commits exactly once per
event and rolls back on any failure so the sequence counter stays in sync
with the event log.
"""

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Ball, Innings, Match
from app.repositories import (
    BallRepository,
    InningsRepository,
    MatchPlayerRepository,
    MatchRepository,
    PlayerRepository,
    PredictionRepository,
)
from app.schemas.ball import (
    BallEvent,
    BallStreamEvent,
    ExtrasSchema,
    PenaltyEvent,
    WicketSchema,
)
from app.schemas.scoreboard import (
    BatterStatLine,
    BowlerStatLine,
    ExtrasTotals,
    InningsScoreboard,
    MatchScoreboard,
)
from app.services.errors import NotFoundError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# allowed wicket types
# ---------------------------------------------------------------------------
_WICKET_TYPES = {
    "bowled",
    "caught",
    "caught_behind",
    "lbw",
    "run_out",
    "stumped",
    "hit_wicket",
    "retired_hurt",
    "retired_out",
    "obstructing_the_field",
}
_FIELDER_REQUIRED = {"caught", "caught_behind", "stumped", "run_out"}
_FIELDER_FORBIDDEN = {"bowled", "lbw", "hit_wicket", "retired_hurt", "retired_out"}
_STRIKER_SIDE = {"bowled", "caught", "caught_behind", "lbw", "stumped", "hit_wicket"}


# ---------------------------------------------------------------------------
# input / output containers
# ---------------------------------------------------------------------------
@dataclass
class DeliveryInput:
    innings_id: int
    batter_id: int
    non_striker_id: int
    bowler_id: int
    runs_batter: int = 0
    extras_wides: int = 0
    extras_noballs: int = 0
    extras_byes: int = 0
    extras_leg_byes: int = 0
    wicket_type: Optional[str] = None
    player_out_id: Optional[int] = None
    fielder_id: Optional[int] = None
    commentary: Optional[str] = None


@dataclass
class PenaltyInput:
    """Input for a standalone penalty event (no participants, no ordinal)."""
    innings_id: int
    scoring_team_id: int
    penalty_runs: int


@dataclass(frozen=True)
class DeliveryResult:
    ball: Ball
    innings: Innings
    match: Match


# ---------------------------------------------------------------------------
# cricket format: overs display
# ---------------------------------------------------------------------------
def overs_display(legal_balls: int) -> str:
    """Convert legal-ball count to cricket over notation (e.g. '1.5')."""
    full_overs = legal_balls // 6
    remainder = legal_balls % 6
    return f"{full_overs}.{remainder}"


def ball_to_stream_event(ball: Ball, innings_no: int) -> BallStreamEvent:
    """Serialize a committed Ball row + innings_no into the Pydantic stream contract."""
    if ball.is_delivery:
        wicket = None
        if ball.wicket_type:
            wicket = WicketSchema(
                type=ball.wicket_type,
                player_out_id=ball.player_out_id,
                fielder_id=ball.fielder_id,
            )
        return BallStreamEvent(
            event="delivery",
            delivery=BallEvent(
                sequence=ball.sequence_no,
                innings=innings_no,
                over=ball.over_number,
                delivery_number_in_over=ball.delivery_number_in_over,
                batter_id=ball.batter_id,
                non_striker_id=ball.non_striker_id,
                bowler_id=ball.bowler_id,
                runs_batter=ball.runs_batter,
                extras=ExtrasSchema(
                    wides=ball.extras_wides,
                    noballs=ball.extras_noballs,
                    byes=ball.extras_byes,
                    leg_byes=ball.extras_leg_byes,
                ),
                total_runs=ball.total_runs,
                wicket=wicket,
                commentary=ball.commentary,
            ),
        )
    return BallStreamEvent(
        event="penalty",
        penalty=PenaltyEvent(
            sequence=ball.sequence_no,
            innings=innings_no,
            over=ball.over_number,
            penalty_runs=ball.extras_penalty,
            scoring_team_id=ball.scoring_team_id,
        ),
    )


def build_ball_ws_payload(
    stream_event: BallStreamEvent, match_external_code: str
) -> dict[str, Any]:
    """Attach WebSocket/PubSub envelope fields to a serialized BallStreamEvent."""
    inner = (
        stream_event.delivery
        if stream_event.event == "delivery"
        else stream_event.penalty
    )
    assert inner is not None
    payload = stream_event.model_dump()
    payload.update(
        {
            "type": "ball",
            "seq": inner.sequence,
            "match_id": match_external_code,
            "innings": inner.innings,
            "over": inner.over,
        }
    )
    return payload


# ---------------------------------------------------------------------------
# scoring service
# ---------------------------------------------------------------------------
class ScoringService:
    """Delivery processing, sequence allocation and scoreboard reading."""

    def __init__(
        self,
        session: Session,
        ball_repository: BallRepository,
        match_repository: MatchRepository,
        innings_repository: InningsRepository,
        match_player_repository: MatchPlayerRepository,
        player_repository: PlayerRepository,
        prediction_repository: Optional[PredictionRepository] = None,
        publisher: Optional[Callable[[str, dict[str, Any]], bool]] = None,
        commentary_enqueuer: Optional[Callable[[int, str, int], bool]] = None,
        summary_enqueuer: Optional[Callable[[int, str, int, int], bool]] = None,
    ) -> None:
        self._session = session
        self._balls = ball_repository
        self._matches = match_repository
        self._innings = innings_repository
        self._squad = match_player_repository
        self._players = player_repository
        self._predictions = prediction_repository or PredictionRepository(session)
        self._publisher = publisher
        self._commentary_enqueuer = commentary_enqueuer
        self._summary_enqueuer = summary_enqueuer

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _require_match(self, match_id: int) -> Match:
        match = self._matches.get_by_id(match_id)
        if match is None:
            raise NotFoundError("match", match_id)
        return match

    def _require_innings(self, match_id: int, innings_id: int) -> Innings:
        innings = self._innings.get_by_id_and_match(innings_id, match_id)
        if innings is None:
            raise NotFoundError("innings", innings_id)
        if innings.status == "completed":
            raise ValueError("innings is already completed")
        return innings

    def _validate_squad_member(self, match_id: int, player_id: int, role: str) -> None:
        if self._squad.get_squad_member(match_id, player_id) is None:
            raise ValueError(f"{role} (player {player_id}) is not in this match's squad")

    # ------------------------------------------------------------------
    # delivery submission
    # ------------------------------------------------------------------
    def _validate_delivery(self, match_id: int, innings: Innings, d: DeliveryInput) -> None:
        if d.batter_id == d.non_striker_id:
            raise ValueError("striker and non-striker must be different players")
        for pid, role in ((d.batter_id, "batter"), (d.non_striker_id, "non-striker"), (d.bowler_id, "bowler")):
            self._validate_squad_member(match_id, pid, role)
        if d.bowler_id in {d.batter_id, d.non_striker_id}:
            raise ValueError("bowler cannot be one of the batters")
        if d.extras_wides and (d.runs_batter or d.extras_noballs):
            raise ValueError("wide cannot carry bat runs or no-ball extras")
        if d.extras_byes and d.extras_leg_byes:
            raise ValueError("byes and leg-byes cannot both be non-zero")
        if any(v < 0 for v in (d.runs_batter, d.extras_wides, d.extras_noballs, d.extras_byes, d.extras_leg_byes)):
            raise ValueError("run and extra values must be non-negative")
        if d.wicket_type is not None:
            if d.wicket_type not in _WICKET_TYPES:
                raise ValueError(f"unsupported wicket type: {d.wicket_type!r}")
            if d.player_out_id is None:
                raise ValueError("player_out_id required when wicket_type is set")
            if d.player_out_id not in {d.batter_id, d.non_striker_id}:
                raise ValueError("dismissed player must be batter or non-striker")
            if d.wicket_type in _STRIKER_SIDE and d.player_out_id != d.batter_id:
                raise ValueError(f"{d.wicket_type} dismissal must remove the striker")
            if d.wicket_type in _FIELDER_REQUIRED and d.fielder_id is None:
                raise ValueError(f"{d.wicket_type} requires a fielder_id")
            if d.wicket_type in _FIELDER_FORBIDDEN and d.fielder_id is not None:
                raise ValueError(f"{d.wicket_type} must not carry a fielder_id")
            if d.fielder_id is not None:
                self._validate_squad_member(match_id, d.fielder_id, "fielder")
        else:
            if d.player_out_id is not None:
                raise ValueError("player_out_id requires wicket_type")

    def _publish_committed_event(self, match: Match, innings: Innings, ball: Ball) -> None:
        """Publish an already-committed event to Redis; failures never roll back DB."""
        if self._publisher is None or not match.external_code:
            return
        try:
            stream_event = ball_to_stream_event(ball, innings.innings_no)
            payload = build_ball_ws_payload(stream_event, match.external_code)
            self._publisher(match.external_code, payload)
        except Exception as exc:
            logger.warning(
                "Post-commit event publish failed for match '%s' seq=%d (%s).",
                match.external_code,
                ball.sequence_no,
                type(exc).__name__,
            )

    def _enqueue_commentary(self, match: Match, ball: Ball) -> None:
        """Queue async AI commentary only after ball commit (never for penalties)."""
        if (
            self._commentary_enqueuer is None
            or not ball.is_delivery
            or not match.external_code
        ):
            return
        try:
            self._commentary_enqueuer(match.id, match.external_code, ball.sequence_no)
        except Exception as exc:
            logger.warning(
                "Commentary enqueue failed for match '%s' seq=%d (%s).",
                match.external_code,
                ball.sequence_no,
                type(exc).__name__,
            )

    def _enqueue_innings_summary(self, match: Match, innings: Innings) -> None:
        """Queue async 3-highlight AI summary only after innings completion commits."""
        if self._summary_enqueuer is None or not match.external_code:
            return
        try:
            self._summary_enqueuer(
                match.id,
                match.external_code,
                innings.id,
                innings.innings_no,
            )
        except Exception as exc:
            logger.warning(
                "Innings summary enqueue failed for match '%s' innings=%d (%s).",
                match.external_code,
                innings.innings_no,
                type(exc).__name__,
            )

    def _check_and_complete_innings(self, match: Match, innings: Innings) -> bool:
        """Transition innings.status to 'completed' when cricket end conditions hold."""
        if innings.status == "completed":
            return False
        agg = self._balls.innings_aggregate(innings.id)
        all_out = agg["wickets"] >= 10
        overs_done = (
            match.format != "TEST" and agg["legal_balls"] >= match.overs_limit * 6
        )
        target_chased = (
            innings.target_runs is not None and agg["runs"] >= innings.target_runs
        )
        if all_out or overs_done or target_chased:
            innings.status = "completed"
            self._session.flush()
            return True
        return False

    def _settle_predictions(self, match: Match, innings: Innings) -> None:
        """Settle eligible overs in an isolated transaction after ball commit.

        Uses a fresh Session bound to the same engine/connection bind so any
        settlement rollback never expires or detaches the already-committed
        ``DeliveryResult`` ORM objects on ``self._session``.
        """
        if not self._predictions.unsettled_overs_for_innings(innings.id):
            return
        settlement_session = Session(
            bind=self._session.get_bind(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        try:
            from app.services.prediction_service import PredictionService

            pred_service = PredictionService(
                session=settlement_session,
                prediction_repository=PredictionRepository(settlement_session),
                match_repository=MatchRepository(settlement_session),
                innings_repository=InningsRepository(settlement_session),
                ball_repository=BallRepository(settlement_session),
                publisher=self._publisher,
            )
            pred_service.settle_pending_overs_for_innings(match, innings)
        except Exception as exc:
            try:
                settlement_session.rollback()
            except Exception:
                pass
            logger.warning(
                "Post-commit prediction settlement failed for match '%s' innings=%d (%s); "
                "committed ball preserved for later recovery.",
                match.external_code,
                innings.innings_no,
                type(exc).__name__,
            )
        finally:
            settlement_session.close()

    def submit_delivery(self, match_id: int, delivery: DeliveryInput) -> DeliveryResult:
        """Validate and persist one delivery; commits exactly once."""
        match = self._require_match(match_id)
        innings = self._require_innings(match_id, delivery.innings_id)
        self._validate_delivery(match_id, innings, delivery)

        legal_so_far = self._balls.legal_balls_in_innings(innings.id)
        over_number = legal_so_far // 6 + 1
        delivery_ordinal = self._balls.next_delivery_ordinal(innings.id, over_number)

        try:
            sequence_no = self._balls.lock_match_and_allocate_sequence(match)
            ball = self._balls.create(
                match_id=match_id,
                innings_id=innings.id,
                sequence_no=sequence_no,
                over_number=over_number,
                delivery_number_in_over=delivery_ordinal,
                is_delivery=True,
                batter_id=delivery.batter_id,
                non_striker_id=delivery.non_striker_id,
                bowler_id=delivery.bowler_id,
                runs_batter=delivery.runs_batter,
                extras_wides=delivery.extras_wides,
                extras_noballs=delivery.extras_noballs,
                extras_byes=delivery.extras_byes,
                extras_leg_byes=delivery.extras_leg_byes,
                extras_penalty=0,
                wicket_type=delivery.wicket_type,
                player_out_id=delivery.player_out_id,
                fielder_id=delivery.fielder_id,
                commentary=delivery.commentary,
            )
            self._predictions.lock_open_for_over(innings.id, over_number)
            innings_completed = self._check_and_complete_innings(match, innings)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        self._publish_committed_event(match, innings, ball)
        self._enqueue_commentary(match, ball)
        if innings_completed:
            self._enqueue_innings_summary(match, innings)
        self._settle_predictions(match, innings)
        return DeliveryResult(ball=ball, innings=innings, match=match)

    # ------------------------------------------------------------------
    # standalone penalty events
    # ------------------------------------------------------------------
    def submit_penalty(self, match_id: int, penalty: PenaltyInput) -> DeliveryResult:
        """Validate and persist one standalone penalty event; commits once.

        Batting-side penalties (scoring_team_id == innings.batting_team_id)
        contribute to the innings total. Fielding-side penalties are stored
        against the same innings_id for sequence ordering but are excluded
        from the batting team's total by the aggregate query.
        """
        match = self._require_match(match_id)
        innings = self._require_innings(match_id, penalty.innings_id)
        participants = self._matches.participating_team_ids(match_id)
        if penalty.scoring_team_id not in participants:
            raise ValueError("scoring team does not participate in this match")
        if penalty.scoring_team_id not in {
            innings.batting_team_id,
            innings.bowling_team_id,
        }:
            raise ValueError("scoring team must be the batting or fielding team")
        if penalty.penalty_runs <= 0:
            raise ValueError("penalty runs must be positive")

        legal_so_far = self._balls.legal_balls_in_innings(innings.id)
        over_number = legal_so_far // 6 + 1

        try:
            sequence_no = self._balls.lock_match_and_allocate_sequence(match)
            ball = self._balls.create(
                match_id=match_id,
                innings_id=innings.id,
                sequence_no=sequence_no,
                over_number=over_number,
                delivery_number_in_over=None,
                is_delivery=False,
                batter_id=None,
                non_striker_id=None,
                bowler_id=None,
                runs_batter=0,
                extras_wides=0,
                extras_noballs=0,
                extras_byes=0,
                extras_leg_byes=0,
                extras_penalty=penalty.penalty_runs,
                scoring_team_id=penalty.scoring_team_id,
                wicket_type=None,
                player_out_id=None,
                fielder_id=None,
            )
            innings_completed = self._check_and_complete_innings(match, innings)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        self._publish_committed_event(match, innings, ball)
        self._enqueue_commentary(match, ball)
        if innings_completed:
            self._enqueue_innings_summary(match, innings)
        self._settle_predictions(match, innings)
        return DeliveryResult(ball=ball, innings=innings, match=match)

    # ------------------------------------------------------------------
    # ball history with correct innings number
    # ------------------------------------------------------------------
    def get_balls_since(self, match_id: int, since_seq: int) -> tuple[list[Ball], dict[int, int]]:
        """Return (balls, innings_no_by_innings_id) in a single joined query."""
        self._require_match(match_id)
        rows = self._balls.list_since_with_innings(match_id, since_seq)
        balls = [ball for ball, _ in rows]
        innings_no_map = {ball.innings_id: innings_no for ball, innings_no in rows}
        return balls, innings_no_map

    def get_replay_snapshot(
        self, external_code: str, since_seq: int
    ) -> tuple[int, int, list[dict[str, Any]]] | None:
        """Capture committed high-water mark H and replay (since_seq, H] in one session."""
        match = self._matches.get_by_external_code(external_code)
        if match is None:
            return None
        high_water_mark = self._matches.get_ball_sequence_counter(match.id)
        if high_water_mark is None:
            return None
        if high_water_mark <= since_seq:
            return match.id, high_water_mark, []
        rows = self._balls.list_since_with_innings(
            match.id, since_seq, max_seq=high_water_mark
        )
        events = [
            build_ball_ws_payload(ball_to_stream_event(ball, innings_no), external_code)
            for ball, innings_no in rows
        ]
        return match.id, high_water_mark, events

    def get_ws_events_since(
        self,
        match_id: int,
        external_code: str,
        since_seq: int,
        max_seq: int | None = None,
    ) -> list[dict[str, Any]]:
        """Recover serialized WebSocket payloads for sequence_no > since_seq."""
        rows = self._balls.list_since_with_innings(match_id, since_seq, max_seq=max_seq)
        return [
            build_ball_ws_payload(ball_to_stream_event(ball, innings_no), external_code)
            for ball, innings_no in rows
        ]

    # ------------------------------------------------------------------
    # scoreboard
    # ------------------------------------------------------------------
    @staticmethod
    def _build_innings_scoreboard(
        innings_no: int,
        agg: dict[str, Any],
        batter_rows: list[dict[str, Any]],
        bowler_rows: list[dict[str, Any]],
        players: dict[int, str],
    ) -> InningsScoreboard:
        legal = int(agg["legal_balls"])
        runs = int(agg["runs"])
        run_rate = round(runs / (legal / 6), 2) if legal > 0 else 0.0

        batters = [
            BatterStatLine(
                player_id=row["player_id"],
                name=players.get(row["player_id"]),
                runs=int(row["runs"]),
                balls_faced=int(row["balls_faced"]),
                is_out=bool(row["is_out"]),
            )
            for row in batter_rows
        ]
        bowlers = [
            BowlerStatLine(
                player_id=row["player_id"],
                name=players.get(row["player_id"]),
                balls=int(row["balls"]),
                runs_conceded=int(row["runs_conceded"]),
            )
            for row in bowler_rows
        ]
        return InningsScoreboard(
            innings=innings_no,
            runs=runs,
            wickets=int(agg["wickets"]),
            legal_balls=legal,
            overs=overs_display(legal),
            run_rate=run_rate,
            extras=ExtrasTotals(
                wides=int(agg["wides"]),
                noballs=int(agg["noballs"]),
                byes=int(agg["byes"]),
                leg_byes=int(agg["leg_byes"]),
                penalties=int(agg["penalties"]),
            ),
            batters=batters,
            bowlers=bowlers,
        )

    def get_scoreboard(self, match_id: int, external_code: str) -> MatchScoreboard:
        self._require_match(match_id)
        innings_rows = self._innings.list_by_match(match_id)
        if not innings_rows:
            return MatchScoreboard(
                match=external_code,
                innings=[
                    InningsScoreboard(
                        innings=1,
                        runs=0,
                        wickets=0,
                        legal_balls=0,
                        overs="0.0",
                        run_rate=0.0,
                        extras=ExtrasTotals(wides=0, noballs=0, byes=0, leg_byes=0, penalties=0),
                    )
                ],
            )

        raw_innings: list[tuple[int, dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]] = []
        player_ids: set[int] = set()
        for inn in innings_rows:
            agg = self._balls.innings_aggregate(inn.id)
            batter_rows = self._balls.batter_stats(inn.id)
            bowler_rows = self._balls.bowler_stats(inn.id)
            for row in batter_rows:
                player_ids.add(int(row["player_id"]))
            for row in bowler_rows:
                player_ids.add(int(row["player_id"]))
            raw_innings.append((inn.innings_no, agg, batter_rows, bowler_rows))

        player_rows = self._players.get_by_ids(list(player_ids)) if player_ids else []
        players = {p.id: p.name for p in player_rows}
        return MatchScoreboard(
            match=external_code,
            innings=[
                self._build_innings_scoreboard(inn_no, agg, batters, bowlers, players)
                for inn_no, agg, batters, bowlers in raw_innings
            ],
        )


def build_scoring_service(
    session: Session,
    publisher: Optional[Callable[[str, dict[str, Any]], bool]] = None,
    commentary_enqueuer: Optional[Callable[[int, str, int], bool]] = None,
    summary_enqueuer: Optional[Callable[[int, str, int, int], bool]] = None,
) -> ScoringService:
    if publisher is None:
        from app.services.realtime import sync_ball_publisher

        publisher = sync_ball_publisher.publish
    if commentary_enqueuer is None:
        from app.services.commentary_service import sync_commentary_enqueuer

        commentary_enqueuer = sync_commentary_enqueuer.enqueue
        if summary_enqueuer is None:
            summary_enqueuer = sync_commentary_enqueuer.enqueue_innings_summary
    return ScoringService(
        session=session,
        ball_repository=BallRepository(session),
        match_repository=MatchRepository(session),
        innings_repository=InningsRepository(session),
        match_player_repository=MatchPlayerRepository(session),
        player_repository=PlayerRepository(session),
        prediction_repository=PredictionRepository(session),
        publisher=publisher,
        commentary_enqueuer=commentary_enqueuer,
        summary_enqueuer=summary_enqueuer,
    )
