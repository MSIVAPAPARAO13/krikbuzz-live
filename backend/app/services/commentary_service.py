"""Asynchronous AI ball-by-ball commentary queue, worker, and generator.

Architecture & guarantees:
- Scoring commits the delivery in PostgreSQL and publishes the ``ball``
  WebSocket event *before* enqueuing a commentary job; AI latency or outages
  never block or fail scoring.
- Jobs are queued in a bounded Redis list (``LLEN < max_queue_size`` enforced
  atomically by Lua) with per-delivery deduplication (``SET NX EX`` on
  ``match_id:sequence_no``), preventing duplicate jobs and unbounded memory.
- Standalone penalty events (``is_delivery=False``) are never enqueued for
  delivery commentary.
- ``CommentaryWorker`` runs a bounded pool of ``asyncio`` workers started once
  per FastAPI process via lifespan, loading grounded context from PostgreSQL
  in ``run_in_threadpool``, retrying transient AI failures with exponential
  backoff, and publishing ``ai_commentary`` events through Redis Pub/Sub.
- Limitation: Because no schema changes (job table or post-commit writes to
  ``balls.commentary``) are permitted, commentary delivery is real-time via
  Redis Pub/Sub rather than durable across offline client periods.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

import redis
import redis.asyncio as aioredis
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.models import Ball
from app.repositories import (
    BallRepository,
    InningsRepository,
    MatchRepository,
    PlayerRepository,
    TeamRepository,
)
from app.services.ai_provider import AIProvider, GeminiAIProvider
from app.services.errors import ServiceUnavailableError
from app.services.scoring_service import overs_display

logger = logging.getLogger(__name__)

DEFAULT_COMMENTARY_QUEUE_KEY = "krikbuzz:queue:commentary"
DEFAULT_COMMENTARY_DEDUP_PREFIX = "krikbuzz:commentary:dedup"

# Atomic bounded enqueue + deduplication Lua script.
# KEYS[1] = queue list key
# KEYS[2] = dedup key (match_id:sequence_no)
# ARGV[1] = max queue length
# ARGV[2] = dedup TTL seconds
# ARGV[3] = serialized JSON job payload
# Returns: 1 = enqueued, 0 = duplicate, -1 = queue full
_BOUNDED_ENQUEUE_LUA = """
local queue_key = KEYS[1]
local dedup_key = KEYS[2]
local max_len = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local payload = ARGV[3]

if redis.call('EXISTS', dedup_key) == 1 then
    return 0
end
if redis.call('LLEN', queue_key) >= max_len then
    return -1
end
local claimed = redis.call('SET', dedup_key, '1', 'NX', 'EX', ttl)
if not claimed then
    return 0
end
redis.call('RPUSH', queue_key, payload)
return 1
"""

_COMMENTARY_SYSTEM_INSTRUCTION = (
    "You are a concise, accurate live cricket commentator. "
    "Write 1 to 2 lively sentences describing ONLY the provided committed "
    "delivery facts. Never invent player names, runs, extras, wickets, or events."
)

_INNINGS_SUMMARY_SYSTEM_INSTRUCTION = (
    "You are an accurate cricket analyst summarizing a completed innings. "
    "Return EXACTLY 3 short bullet highlights separated by newlines, using ONLY "
    "the provided factual scoreboard numbers and player names. Never invent "
    "any player, run total, wicket, or event not present in the facts."
)


class SyncCommentaryEnqueuer:
    """Thread-safe, connection-pooled Redis enqueuer for committed deliveries."""

    def __init__(
        self,
        redis_url: str,
        *,
        queue_key: str = DEFAULT_COMMENTARY_QUEUE_KEY,
        dedup_prefix: str = DEFAULT_COMMENTARY_DEDUP_PREFIX,
        max_queue_size: int = 256,
        dedup_ttl_seconds: int = 3600,
    ) -> None:
        self._url = redis_url
        self._queue_key = queue_key
        self._dedup_prefix = dedup_prefix
        self._max_queue_size = max_queue_size
        self._dedup_ttl_seconds = dedup_ttl_seconds
        self._lock = threading.Lock()
        self._client: redis.Redis | None = None

    def _get_client(self) -> redis.Redis:
        if self._client is None:
            with self._lock:
                if self._client is None:
                    self._client = redis.Redis.from_url(
                        self._url,
                        encoding="utf-8",
                        decode_responses=True,
                        socket_connect_timeout=1.0,
                        socket_timeout=1.0,
                    )
        return self._client

    def enqueue(self, match_id: int, external_code: str, sequence_no: int) -> bool:
        """Enqueue a commentary job after ball commit; never raises."""
        dedup_key = f"{self._dedup_prefix}:{match_id}:{sequence_no}"
        job_json = json.dumps(
            {
                "kind": "delivery",
                "match_id": match_id,
                "external_code": external_code,
                "sequence_no": sequence_no,
            },
            separators=(",", ":"),
        )
        return self._enqueue_payload(dedup_key, job_json, external_code, f"seq={sequence_no}")

    def enqueue_innings_summary(
        self, match_id: int, external_code: str, innings_id: int, innings_no: int
    ) -> bool:
        """Enqueue an async AI innings summary job after innings completion; never raises."""
        dedup_key = f"{self._dedup_prefix}:summary:{match_id}:{innings_id}"
        job_json = json.dumps(
            {
                "kind": "innings_summary",
                "match_id": match_id,
                "external_code": external_code,
                "innings_id": innings_id,
                "innings_no": innings_no,
            },
            separators=(",", ":"),
        )
        return self._enqueue_payload(dedup_key, job_json, external_code, f"innings={innings_no}")

    def _enqueue_payload(
        self, dedup_key: str, job_json: str, external_code: str, label: str
    ) -> bool:
        try:
            res = int(
                self._get_client().eval(
                    _BOUNDED_ENQUEUE_LUA,
                    2,
                    self._queue_key,
                    dedup_key,
                    str(self._max_queue_size),
                    str(self._dedup_ttl_seconds),
                    job_json,
                )
            )
            if res == -1:
                logger.warning(
                    "Commentary queue full (limit=%d); dropping %s for match '%s'.",
                    self._max_queue_size,
                    label,
                    external_code,
                )
                return False
            return res == 1
        except Exception as exc:
            logger.warning(
                "Failed to enqueue commentary job for match '%s' %s (%s).",
                external_code,
                label,
                type(exc).__name__,
            )
            return False

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None


_settings = get_settings()
sync_commentary_enqueuer = SyncCommentaryEnqueuer(
    _settings.redis_url,
    max_queue_size=_settings.commentary_queue_size,
)


def load_grounded_delivery_context(
    session: Session, match_id: int, sequence_no: int
) -> dict[str, Any] | None:
    """Load factual delivery & innings context from PostgreSQL in minimal queries."""
    match = MatchRepository(session).get_by_id(match_id)
    if match is None:
        return None
    ball = BallRepository(session).get_by_match_and_sequence(match_id, sequence_no)
    if ball is None or not ball.is_delivery:
        return None
    innings = InningsRepository(session).get_by_id_and_match(ball.innings_id, match_id)
    if innings is None:
        return None

    teams = {
        t.id: t.name
        for t in TeamRepository(session).get_by_ids(
            [innings.batting_team_id, innings.bowling_team_id]
        )
    }
    player_ids = [
        pid
        for pid in (
            ball.batter_id,
            ball.non_striker_id,
            ball.bowler_id,
            ball.player_out_id,
            ball.fielder_id,
        )
        if pid is not None
    ]
    players = {
        p.id: p.name for p in PlayerRepository(session).get_by_ids(player_ids)
    }
    ball_repo = BallRepository(session)
    agg = ball_repo.innings_aggregate(innings.id)
    recent = ball_repo.recent_deliveries_in_innings(
        innings.id, before_seq=ball.sequence_no, limit=3
    )

    return {
        "match_code": match.external_code,
        "format": match.format,
        "venue": match.venue,
        "batting_team": teams.get(innings.batting_team_id, "Batting Team"),
        "bowling_team": teams.get(innings.bowling_team_id, "Bowling Team"),
        "innings": innings.innings_no,
        "over": ball.over_number,
        "ball_in_over": ball.delivery_number_in_over,
        "sequence_no": ball.sequence_no,
        "batter": players.get(ball.batter_id, "Batter"),
        "non_striker": players.get(ball.non_striker_id, "Non-striker"),
        "bowler": players.get(ball.bowler_id, "Bowler"),
        "runs_batter": ball.runs_batter,
        "extras": {
            "wides": ball.extras_wides,
            "noballs": ball.extras_noballs,
            "byes": ball.extras_byes,
            "leg_byes": ball.extras_leg_byes,
        },
        "total_runs_on_ball": ball.total_runs,
        "is_legal": ball.is_legal,
        "wicket_type": ball.wicket_type,
        "player_out": players.get(ball.player_out_id) if ball.player_out_id else None,
        "fielder": players.get(ball.fielder_id) if ball.fielder_id else None,
        "innings_score": {
            "runs": int(agg["runs"]),
            "wickets": int(agg["wickets"]),
            "overs": overs_display(int(agg["legal_balls"])),
        },
        "recent_deliveries": [
            {
                "over": r.over_number,
                "ball": r.delivery_number_in_over,
                "runs": r.total_runs,
                "wicket": r.wicket_type,
            }
            for r in recent
        ],
    }


def load_grounded_innings_summary_context(
    session: Session, match_id: int, innings_id: int
) -> dict[str, Any] | None:
    """Load factual completed-innings summary context from PostgreSQL."""
    match = MatchRepository(session).get_by_id(match_id)
    if match is None:
        return None
    innings = InningsRepository(session).get_by_id_and_match(innings_id, match_id)
    if innings is None:
        return None

    teams = {
        t.id: t.name
        for t in TeamRepository(session).get_by_ids(
            [innings.batting_team_id, innings.bowling_team_id]
        )
    }
    ball_repo = BallRepository(session)
    agg = ball_repo.innings_aggregate(innings.id)
    batter_rows = ball_repo.batter_stats(innings.id)
    bowler_rows = ball_repo.bowler_stats(innings.id)
    player_ids = list(
        {
            *(int(row["player_id"]) for row in batter_rows),
            *(int(row["player_id"]) for row in bowler_rows),
        }
    )
    players = (
        {p.id: p.name for p in PlayerRepository(session).get_by_ids(player_ids)}
        if player_ids
        else {}
    )
    legal_balls = int(agg["legal_balls"])
    runs = int(agg["runs"])
    wickets = int(agg["wickets"])
    run_rate = round((runs * 6.0) / legal_balls, 2) if legal_balls > 0 else 0.0

    top_batters = sorted(
        batter_rows,
        key=lambda r: (-int(r["runs"]), int(r["balls_faced"]), int(r["player_id"])),
    )[:3]
    top_bowlers = sorted(
        bowler_rows,
        key=lambda r: (int(r["runs_conceded"]), -int(r["balls"]), int(r["player_id"])),
    )[:3]

    return {
        "match_code": match.external_code,
        "format": match.format,
        "venue": match.venue,
        "innings": innings.innings_no,
        "target_runs": innings.target_runs,
        "batting_team": teams.get(innings.batting_team_id, "Batting Team"),
        "bowling_team": teams.get(innings.bowling_team_id, "Bowling Team"),
        "score": {
            "runs": runs,
            "wickets": wickets,
            "overs": overs_display(legal_balls),
            "run_rate": run_rate,
        },
        "top_batters": [
            {
                "name": players.get(int(row["player_id"]), f"Player #{row['player_id']}"),
                "runs": int(row["runs"]),
                "balls_faced": int(row["balls_faced"]),
                "is_out": bool(row["is_out"]),
            }
            for row in top_batters
        ],
        "top_bowlers": [
            {
                "name": players.get(int(row["player_id"]), f"Player #{row['player_id']}"),
                "balls": int(row["balls"]),
                "runs_conceded": int(row["runs_conceded"]),
                "overs": overs_display(int(row["balls"])),
            }
            for row in top_bowlers
        ],
    }


def _parse_summary_highlights(raw_text: str) -> list[str]:
    """Parse AI response into at most 3 non-empty factual bullet strings."""
    lines: list[str] = []
    for raw_line in raw_text.splitlines():
        cleaned = raw_line.strip()
        if not cleaned:
            continue
        cleaned = cleaned.lstrip("-*•").strip()
        if len(cleaned) >= 3 and cleaned[0].isdigit() and cleaned[1] in {".", ")"}:
            cleaned = cleaned[2:].strip()
        cleaned = " ".join(cleaned.split()).strip()
        if cleaned:
            lines.append(cleaned)
        if len(lines) >= 3:
            break
    return lines


class AICommentaryService:
    """Generates short cricket commentary from grounded delivery context."""

    def __init__(
        self,
        provider: AIProvider | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._provider = provider or GeminiAIProvider(self._settings)

    async def generate(self, context: dict[str, Any]) -> str:
        prompt = (
            "Generate concise live cricket commentary for this committed delivery:\n"
            f"{json.dumps(context, separators=(',', ':'))}"
        )
        text = await self._provider.generate_text(
            model=self._settings.ai_commentary_model,
            system_instruction=_COMMENTARY_SYSTEM_INSTRUCTION,
            prompt=prompt,
            timeout_seconds=self._settings.ai_timeout_seconds,
        )
        cleaned = " ".join(text.split()).strip()
        if not cleaned:
            raise ServiceUnavailableError("empty commentary generated")
        return cleaned

    async def generate_innings_summary(self, context: dict[str, Any]) -> list[str]:
        """Generate 3 grounded highlights for a completed innings."""
        prompt = (
            "Provide 3 concise factual highlights summarizing this completed innings:\n"
            f"{json.dumps(context, separators=(',', ':'))}"
        )
        text = await self._provider.generate_text(
            model=self._settings.ai_commentary_model,
            system_instruction=_INNINGS_SUMMARY_SYSTEM_INSTRUCTION,
            prompt=prompt,
            timeout_seconds=self._settings.ai_timeout_seconds,
        )
        highlights = _parse_summary_highlights(text)
        if not highlights:
            raise ServiceUnavailableError("empty innings summary generated")
        return highlights[:3]


class CommentaryWorker:
    """Bounded async worker pool consuming committed delivery jobs from Redis."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        redis_client_provider: Callable[[], aioredis.Redis],
        publisher: Callable[[str, dict[str, Any]], Awaitable[bool]],
        *,
        commentary_service: AICommentaryService | None = None,
        settings: Settings | None = None,
        queue_key: str = DEFAULT_COMMENTARY_QUEUE_KEY,
        retry_base_delay: float = 0.25,
    ) -> None:
        self._session_factory = session_factory
        self._get_redis = redis_client_provider
        self._publisher = publisher
        self._settings = settings or get_settings()
        self._commentary = commentary_service or AICommentaryService(
            settings=self._settings
        )
        self._queue_key = queue_key
        self._retry_base_delay = retry_base_delay

        self._lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []
        self._local_queue: asyncio.Queue[dict[str, Any]] | None = None

    @property
    def running(self) -> bool:
        return any(not t.done() for t in self._tasks)

    async def start(self) -> None:
        """Start 1 Redis pop dispatcher + configured bounded worker tasks (idempotent)."""
        async with self._lock:
            if self.running:
                return
            self._stop_event.clear()
            concurrency = max(1, int(self._settings.commentary_worker_concurrency))
            self._local_queue = asyncio.Queue(maxsize=max(2, concurrency * 2))
            self._tasks = [
                asyncio.create_task(
                    self._redis_dispatcher_loop(),
                    name="ai-commentary-dispatcher",
                )
            ] + [
                asyncio.create_task(
                    self._worker_loop(idx),
                    name=f"ai-commentary-worker-{idx}",
                )
                for idx in range(concurrency)
            ]

    async def stop(self) -> None:
        """Gracefully stop all worker tasks without leaving dangling coroutines."""
        self._stop_event.set()
        async with self._lock:
            tasks = list(self._tasks)
            self._tasks.clear()
            self._local_queue = None
        if not tasks:
            return
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _load_context_sync(
        self, match_id: int, sequence_no: int
    ) -> dict[str, Any] | None:
        session = self._session_factory()
        try:
            return load_grounded_delivery_context(session, match_id, sequence_no)
        finally:
            session.close()

    def _load_innings_context_sync(
        self, match_id: int, innings_id: int
    ) -> dict[str, Any] | None:
        session = self._session_factory()
        try:
            return load_grounded_innings_summary_context(session, match_id, innings_id)
        finally:
            session.close()

    def _save_commentary_sync(
        self, match_id: int, sequence_no: int, text: str
    ) -> None:
        session = self._session_factory()
        try:
            ball = session.scalar(
                select(Ball).where(
                    Ball.match_id == match_id,
                    Ball.sequence_no == sequence_no,
                )
            )
            if ball is not None and ball.is_delivery and not ball.commentary:
                ball.commentary = text
                session.commit()
        except Exception as exc:
            session.rollback()
            logger.warning(
                "Failed to persist commentary for match_id=%d seq=%d (%s).",
                match_id,
                sequence_no,
                type(exc).__name__,
            )
        finally:
            session.close()

    async def process_job(self, job: dict[str, Any]) -> bool:
        """Process one delivery commentary or innings summary job with bounded retries."""
        if job.get("kind") == "innings_summary":
            return await self._process_innings_summary_job(job)

        match_id = int(job["match_id"])
        external_code = str(job["external_code"])
        sequence_no = int(job["sequence_no"])

        context = await run_in_threadpool(
            self._load_context_sync, match_id, sequence_no
        )
        if context is None:
            return False

        max_attempts = max(1, int(self._settings.ai_max_retries) + 1)
        last_exc: Exception | None = None
        text: str | None = None
        for attempt in range(max_attempts):
            try:
                text = await self._commentary.generate(context)
                break
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < max_attempts and not self._stop_event.is_set():
                    delay = self._retry_base_delay * (2**attempt)
                    try:
                        await asyncio.wait_for(
                            self._stop_event.wait(), timeout=delay
                        )
                        return False
                    except asyncio.TimeoutError:
                        pass

        if text is None:
            logger.warning(
                "AI commentary failed after %d attempts for match '%s' seq=%d (%s).",
                max_attempts,
                external_code,
                sequence_no,
                type(last_exc).__name__ if last_exc else "UnknownError",
            )
            return False

        payload = {
            "type": "ai_commentary",
            "match_id": external_code,
            "sequence_no": sequence_no,
            "text": text,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await run_in_threadpool(
            self._save_commentary_sync, match_id, sequence_no, text
        )
        try:
            await self._publisher(external_code, payload)
        except Exception as exc:
            logger.warning(
                "Failed to publish ai_commentary for match '%s' seq=%d (%s).",
                external_code,
                sequence_no,
                type(exc).__name__,
            )
        return True

    async def _process_innings_summary_job(self, job: dict[str, Any]) -> bool:
        """Process one innings-completion highlight job with bounded retries."""
        match_id = int(job["match_id"])
        external_code = str(job["external_code"])
        innings_id = int(job["innings_id"])
        innings_no = int(job.get("innings_no", 1))

        context = await run_in_threadpool(
            self._load_innings_context_sync, match_id, innings_id
        )
        if context is None:
            return False

        max_attempts = max(1, int(self._settings.ai_max_retries) + 1)
        last_exc: Exception | None = None
        highlights: list[str] | None = None
        for attempt in range(max_attempts):
            try:
                highlights = await self._commentary.generate_innings_summary(context)
                break
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < max_attempts and not self._stop_event.is_set():
                    delay = self._retry_base_delay * (2**attempt)
                    try:
                        await asyncio.wait_for(
                            self._stop_event.wait(), timeout=delay
                        )
                        return False
                    except asyncio.TimeoutError:
                        pass

        if highlights is None:
            logger.warning(
                "AI innings summary failed after %d attempts for match '%s' innings=%d (%s).",
                max_attempts,
                external_code,
                innings_no,
                type(last_exc).__name__ if last_exc else "UnknownError",
            )
            return False

        payload = {
            "type": "ai_innings_summary",
            "match_id": external_code,
            "innings": context["innings"],
            "batting_team": context["batting_team"],
            "bowling_team": context["bowling_team"],
            "score": context["score"],
            "highlights": highlights,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            await self._publisher(external_code, payload)
        except Exception as exc:
            logger.warning(
                "Failed to publish ai_innings_summary for match '%s' innings=%d (%s).",
                external_code,
                innings_no,
                type(exc).__name__,
            )
        return True

    async def _redis_dispatcher_loop(self) -> None:
        """Single Redis BLPOP loop fanning out jobs to bounded local worker tasks."""
        while not self._stop_event.is_set():
            try:
                client = self._get_redis()
                item = await client.blpop(self._queue_key, timeout=1)
                if item is None:
                    continue
                _, raw_job = item
                job = json.loads(raw_job)
                if isinstance(job, dict) and self._local_queue is not None:
                    await self._local_queue.put(job)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(
                    "Commentary dispatcher error (%s); backing off.",
                    type(exc).__name__,
                )
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass

    async def _worker_loop(self, worker_idx: int) -> None:
        while not self._stop_event.is_set():
            try:
                if self._local_queue is None:
                    return
                job = await self._local_queue.get()
                try:
                    await self.process_job(job)
                finally:
                    self._local_queue.task_done()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(
                    "Commentary worker %d error (%s); backing off.",
                    worker_idx,
                    type(exc).__name__,
                )
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass
