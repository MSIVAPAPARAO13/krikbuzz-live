r"""Continuous demo simulator and single-delivery generator.

The continuous simulator targets the 'demo' match, persisting one delivery
every ~2 seconds until the match completes or is stopped.  It is a standalone
worker: never imported by the FastAPI lifespan and never run per-request.

``generate_one_delivery`` is shared by the simulator and the admin simulate
API endpoint, ensuring both use the same scoring service and validation path.

Duplicate-worker protection: the simulator acquires a PostgreSQL session-
level advisory lock (pg_try_advisory_lock) before entering the main loop.
A second process targeting the same demo match will find the lock taken and
exit immediately with a clear log message.  The lock is automatically
released when the database session closes (graceful shutdown or crash), so
the system never stays permanently locked.

PowerShell start:
  .\.venv\Scripts\python.exe -m app.services.simulator

Stop with Ctrl-C.
"""

import argparse
import hashlib
import logging
import random
import signal
import threading
import time
from typing import Optional

from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.repositories import InningsRepository, MatchPlayerRepository, MatchRepository
from app.services.errors import NotFoundError
from app.services.scoring_service import DeliveryInput, ScoringService

logger = logging.getLogger(__name__)

DEMO_CODE = "demo"
DELIVERY_INTERVAL_SECONDS = 2.0


def advisory_lock_key(match_code: str = DEMO_CODE) -> int:
    """Derive a deterministic signed 64-bit PostgreSQL advisory lock key per match."""
    digest = hashlib.sha256(f"krikbuzz:simulator:{match_code}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=True)

# Realistic delivery weight distribution
_OUTCOMES = [
    (40, "dot"),   # dot ball
    (25, "runs"),  # 1-6 batter runs
    (15, "wide"),
    (8, "noball"),
    (5, "bye"),
    (4, "legbye"),
    (3, "wicket"),
]
_WEIGHTS = [w for w, _ in _OUTCOMES]
_LABELS = [l for _, l in _OUTCOMES]

_WICKET_TYPES_BY_PROBABILITY = [
    ("bowled", 30),
    ("caught", 30),
    ("lbw", 15),
    ("run_out", 10),
    ("stumped", 8),
    ("caught_behind", 5),
    ("hit_wicket", 2),
]
_WK_WEIGHTS = [w for _, w in _WICKET_TYPES_BY_PROBABILITY]
_WK_TYPES = [t for t, _ in _WICKET_TYPES_BY_PROBABILITY]

_FIELDER_REQUIRED = {"caught", "caught_behind", "stumped", "run_out"}


def generate_one_delivery(scoring_service: ScoringService, match_id: int):
    """Generate and persist one random valid delivery.

    Picks the first active innings, selects random squad players, generates
    a plausible delivery, and delegates to ScoringService.submit_delivery.
    Returns the DeliveryResult on success; raises NotFoundError or ValueError
    on structural problems (no innings, no squad).
    """
    match = scoring_service._matches.get_by_id(match_id)
    if match is None:
        raise NotFoundError("match", match_id)

    innings_rows = scoring_service._innings.list_by_match(match_id)
    active_innings = [i for i in innings_rows if i.status == "in_progress"]
    if not active_innings:
        raise ValueError("no active innings for this match")

    innings = active_innings[0]
    participants = scoring_service._matches.participating_team_ids(match_id)
    team_id_list = sorted(participants)
    batting_team_id = innings.batting_team_id
    bowling_team_id = (
        team_id_list[0] if team_id_list[0] != batting_team_id else team_id_list[1]
    )

    batting_squad = scoring_service._squad.list_team_squad(match_id, batting_team_id)
    bowling_squad = scoring_service._squad.list_team_squad(match_id, bowling_team_id)
    if len(batting_squad) < 2 or not bowling_squad:
        raise ValueError("match squads are incomplete")

    batting_players = [m.player_id for m in batting_squad]
    bowling_players = [m.player_id for m in bowling_squad]

    batter_id = random.choice(batting_players)
    non_striker_id = random.choice([p for p in batting_players if p != batter_id])
    bowler_id = random.choice(bowling_players)

    outcome = random.choices(_LABELS, weights=_WEIGHTS, k=1)[0]
    runs_batter = 0
    extras_wides = 0
    extras_noballs = 0
    extras_byes = 0
    extras_leg_byes = 0
    wicket_type = None
    player_out_id = None
    fielder_id = None

    if outcome == "dot":
        pass
    elif outcome == "runs":
        runs_batter = random.choices([1, 2, 3, 4, 6], weights=[30, 15, 5, 25, 25], k=1)[0]
    elif outcome == "wide":
        extras_wides = 1
    elif outcome == "noball":
        extras_noballs = 1
        runs_batter = random.choices([0, 1], weights=[70, 30], k=1)[0]
    elif outcome == "bye":
        extras_byes = random.choices([1, 2, 3, 4], weights=[60, 20, 10, 10], k=1)[0]
    elif outcome == "legbye":
        extras_leg_byes = random.choices([1, 2, 3, 4], weights=[60, 20, 10, 10], k=1)[0]
    else:  # wicket
        wicket_type = random.choices(_WK_TYPES, weights=_WK_WEIGHTS, k=1)[0]
        player_out_id = batter_id
        if wicket_type in _FIELDER_REQUIRED:
            fielder_id = random.choice(bowling_players)

    delivery = DeliveryInput(
        innings_id=innings.id,
        batter_id=batter_id,
        non_striker_id=non_striker_id,
        bowler_id=bowler_id,
        runs_batter=runs_batter,
        extras_wides=extras_wides,
        extras_noballs=extras_noballs,
        extras_byes=extras_byes,
        extras_leg_byes=extras_leg_byes,
        wicket_type=wicket_type,
        player_out_id=player_out_id,
        fielder_id=fielder_id,
    )
    return scoring_service.submit_delivery(match_id, delivery)


def _build_service_in_session():
    from app.db.session import SessionLocal
    from app.services.scoring_service import build_scoring_service
    session = SessionLocal()
    service = build_scoring_service(session)
    return session, service


def _open_lock_connection():
    from app.db.database import engine

    return engine.connect().execution_options(isolation_level="AUTOCOMMIT")


def acquire_simulator_lock(conn, match_code: str = DEMO_CODE) -> bool:
    """Try to acquire the session-level advisory lock for ``match_code``.

    Expects a dedicated connection (e.g. AUTOCOMMIT ``Connection``) that stays
    open for the lifetime of the worker so PostgreSQL holds the session-level
    lock without sitting idle in a transaction.
    """
    key = advisory_lock_key(match_code)
    result = conn.execute(
        text("SELECT pg_try_advisory_lock(:key)"), {"key": key}
    ).scalar_one()
    return bool(result)


def release_simulator_lock(conn, match_code: str = DEMO_CODE) -> None:
    """Release the session-level advisory lock (idempotent)."""
    key = advisory_lock_key(match_code)
    try:
        conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    except Exception:
        try:
            conn.invalidate()
        except Exception:
            pass


def run_demo_simulator(
    target_code: str = DEMO_CODE,
    *,
    max_deliveries: Optional[int] = None,
    interval_seconds: float = DELIVERY_INTERVAL_SECONDS,
) -> int:
    """Main loop for the continuous demo simulator.

    Runs until stopped (SIGINT/SIGTERM), ``max_deliveries`` is reached, or the
    demo match has no active innings. Logs every delivery; recovers from
    transient DB errors. Always releases its advisory lock and closes the lock
    connection on exit.
    """
    logger.info("Demo simulator starting. Target match: %s", target_code)
    stop_event = threading.Event()
    prev_sigint = None
    prev_sigterm = None

    def _handle_stop(signum, _frame) -> None:
        logger.info("Received signal %d; stopping simulator gracefully.", signum)
        stop_event.set()

    if threading.current_thread() is threading.main_thread():
        prev_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, _handle_stop)
        if hasattr(signal, "SIGTERM"):
            prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, _handle_stop)

    lock_conn = None
    acquired = False
    deliveries_generated = 0
    try:
        lock_conn = _open_lock_connection()
        acquired = acquire_simulator_lock(lock_conn, target_code)
        if not acquired:
            logger.error(
                "Another simulator is already running for match '%s'. "
                "Only one worker per target match is allowed. Exiting.",
                target_code,
            )
            return 0
        logger.info("Advisory lock acquired for '%s' — single-worker protection active.", target_code)

        consecutive_errors = 0
        while not stop_event.is_set():
            if max_deliveries is not None and deliveries_generated >= max_deliveries:
                logger.info("Reached max_deliveries=%d; exiting.", max_deliveries)
                break

            session, service = _build_service_in_session()
            try:
                match = service._matches.get_by_external_code(target_code)
                if match is None:
                    logger.error(
                        "Demo match '%s' not found. Run seed_demo.py --confirm first.",
                        target_code,
                    )
                    break

                innings_rows = service._innings.list_by_match(match.id)
                active = [i for i in innings_rows if i.status == "in_progress"]
                if not active:
                    logger.info("No active innings for demo match. Simulator stopping.")
                    break

                result = generate_one_delivery(service, match.id)
                deliveries_generated += 1
                consecutive_errors = 0
                logger.info(
                    "seq=%d over=%d ball=%d batter=%d bowler=%d runs=%d",
                    result.ball.sequence_no,
                    result.ball.over_number,
                    result.ball.delivery_number_in_over,
                    result.ball.batter_id,
                    result.ball.bowler_id,
                    result.ball.total_runs,
                )
            except (OperationalError, SQLAlchemyError) as exc:
                consecutive_errors += 1
                logger.warning("DB error %d: %s", consecutive_errors, exc)
                if consecutive_errors >= 5:
                    logger.error("Too many consecutive errors, stopping simulator.")
                    break
                stop_event.wait(5.0)
                continue
            except ValueError as exc:
                logger.warning("Delivery skipped: %s", exc)
            except Exception as exc:
                logger.error("Unexpected error: %s", exc)
                break
            finally:
                session.close()

            if max_deliveries is not None and deliveries_generated >= max_deliveries:
                break
            if stop_event.wait(max(0.0, interval_seconds)):
                break
    except KeyboardInterrupt:
        logger.info("Simulator stopped by operator (Ctrl-C).")
    except Exception as exc:
        logger.error("Could not acquire or maintain advisory lock: %s", exc)
    finally:
        if prev_sigint is not None:
            signal.signal(signal.SIGINT, prev_sigint)
        if prev_sigterm is not None and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, prev_sigterm)
        from app.services.commentary_service import sync_commentary_enqueuer
        from app.services.realtime import sync_ball_publisher

        sync_commentary_enqueuer.close()
        sync_ball_publisher.close()
        if lock_conn is not None:
            if acquired:
                release_simulator_lock(lock_conn, target_code)
            lock_conn.close()
        logger.info("Demo simulator exited (deliveries=%d).", deliveries_generated)
    return deliveries_generated


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Krikbuzz Live continuous demo match simulator")
    parser.add_argument("--match", default=DEMO_CODE, help="Target match external_code (default: demo)")
    parser.add_argument("--max-deliveries", type=int, default=None, help="Optional cap for bounded runs")
    parser.add_argument("--interval", type=float, default=DELIVERY_INTERVAL_SECONDS, help="Seconds between balls")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run_demo_simulator(
        target_code=args.match,
        max_deliveries=args.max_deliveries,
        interval_seconds=args.interval,
    )
