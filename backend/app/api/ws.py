"""Public WebSocket endpoint for live ball-by-ball streaming & replay recovery.

Route: ``GET /ws?matchId=demo&since=0``

Implements the six-step race-safe replay & recovery algorithm:
- Step A: Subscribe to Redis and register the bounded client buffer first.
- Step B: Capture the committed high-water mark H from PostgreSQL.
- Step C: Replay stored events satisfying ``since < sequence_no <= H``.
- Step D: Drain, sort, and deduplicate buffered live events with ``seq > H``.
- Step E: Stream live events from the process-wide Redis subscriber.
- Step F: Detect sequence gaps (``seq > last_sent + 1``) or Redis reconnects
  and recover missing events from PostgreSQL in ascending order without
  duplicates.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import SessionLocal
from app.repositories import MatchRepository
from app.services.realtime import ClientHandle, RealtimeHub, RealtimeUnavailableError
from app.services.scoring_service import build_scoring_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])

HEARTBEAT_INTERVAL_SECONDS = 25.0
SEND_TIMEOUT_SECONDS = 2.0


def _get_session_factory(websocket: WebSocket) -> sessionmaker[Session]:
    factory = getattr(websocket.app.state, "db_session_factory", None)
    return factory if factory is not None else SessionLocal


def _get_realtime_hub(websocket: WebSocket) -> RealtimeHub:
    return websocket.app.state.realtime


def _validate_active_match(
    session_factory: sessionmaker[Session], external_code: str
) -> int | None:
    session = session_factory()
    try:
        match = MatchRepository(session).get_by_external_code(external_code)
        return match.id if match is not None else None
    finally:
        session.close()


def _load_replay_snapshot(
    session_factory: sessionmaker[Session], external_code: str, since_seq: int
) -> tuple[int, int, list[dict[str, Any]]] | None:
    session = session_factory()
    try:
        service = build_scoring_service(session)
        return service.get_replay_snapshot(external_code, since_seq)
    finally:
        session.close()


def _load_events_since(
    session_factory: sessionmaker[Session],
    match_id: int,
    external_code: str,
    since_seq: int,
    max_seq: int | None = None,
) -> list[dict[str, Any]]:
    session = session_factory()
    try:
        service = build_scoring_service(session)
        return service.get_ws_events_since(
            match_id, external_code, since_seq, max_seq=max_seq
        )
    finally:
        session.close()


def _parse_since(raw_since: str | None) -> int | None:
    if raw_since is None or raw_since == "":
        return 0
    try:
        value = int(raw_since)
    except ValueError:
        return None
    if value < 0:
        return None
    return value


_DEFAULT_WEBSOCKET_SEND_JSON = WebSocket.send_json


async def _send_json_safe(websocket: WebSocket, payload: dict[str, Any]) -> None:
    raw_json = getattr(payload, "raw_json", None)
    send_json_fn = getattr(websocket, "send_json", None)
    if raw_json and getattr(send_json_fn, "__func__", None) is _DEFAULT_WEBSOCKET_SEND_JSON:
        await asyncio.wait_for(websocket.send_text(raw_json), timeout=SEND_TIMEOUT_SECONDS)
        return
    await asyncio.wait_for(websocket.send_json(payload), timeout=SEND_TIMEOUT_SECONDS)


async def _send_ball_with_gap_recovery(
    *,
    websocket: WebSocket,
    msg: dict[str, Any],
    last_sent: int,
    match_id: int,
    match_code: str,
    session_factory: sessionmaker[Session],
) -> int:
    seq = int(msg["seq"])
    if seq <= last_sent:
        return last_sent

    if seq > last_sent + 1:
        recovered = await run_in_threadpool(
            _load_events_since,
            session_factory,
            match_id,
            match_code,
            last_sent,
            seq - 1,
        )
        for rec in recovered:
            rec_seq = int(rec["seq"])
            if rec_seq > last_sent:
                await _send_json_safe(websocket, rec)
                last_sent = rec_seq

    if seq > last_sent:
        await _send_json_safe(websocket, msg)
        last_sent = seq
    return last_sent


async def _resync_from_db(
    *,
    websocket: WebSocket,
    last_sent: int,
    match_id: int,
    match_code: str,
    session_factory: sessionmaker[Session],
) -> int:
    recovered = await run_in_threadpool(
        _load_events_since,
        session_factory,
        match_id,
        match_code,
        last_sent,
    )
    for rec in recovered:
        rec_seq = int(rec["seq"])
        if rec_seq > last_sent:
            await _send_json_safe(websocket, rec)
            last_sent = rec_seq
    return last_sent


@router.websocket("/ws")
async def match_balls_ws(
    websocket: WebSocket,
    matchId: str | None = None,
    since: str | None = None,
) -> None:
    """Stream ball-by-ball events for ``matchId`` starting after ``since``."""
    match_code = (matchId or "").strip()
    since_seq = _parse_since(since)
    if not match_code or len(match_code) > 30 or since_seq is None:
        await websocket.close(code=1008)
        return

    session_factory = _get_session_factory(websocket)
    match_id = await run_in_threadpool(_validate_active_match, session_factory, match_code)
    if match_id is None:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    hub = _get_realtime_hub(websocket)
    handle: ClientHandle | None = None
    send_lock = asyncio.Lock()

    async def send_locked(payload: dict[str, Any]) -> None:
        async with send_lock:
            await _send_json_safe(websocket, payload)

    try:
        # STEP A: Register client & confirm Redis subscription before capturing H.
        try:
            handle = await hub.register_client(match_code, websocket)
        except RealtimeUnavailableError:
            try:
                await send_locked(
                    {
                        "type": "error",
                        "code": "redis_unavailable",
                        "recoverable": True,
                        "detail": "real-time stream temporarily unavailable; please reconnect",
                    }
                )
            except Exception:
                pass
            await websocket.close(code=1013)
            return

        # Optional test hook invoked strictly between Step A and Step B to
        # verify zero-gap replay when a delivery is committed mid-replay.
        before_hwm_hook: Callable[[], Any] | None = getattr(
            websocket.app.state, "ws_before_replay_hook", None
        )
        if before_hwm_hook is not None:
            hook_res = before_hwm_hook()
            if asyncio.iscoroutine(hook_res):
                await hook_res

        # STEP B & C: Capture committed high-water mark H and replay (since, H].
        snapshot = await run_in_threadpool(
            _load_replay_snapshot, session_factory, match_code, since_seq
        )
        if snapshot is None:
            await websocket.close(code=1008)
            return
        match_id, high_water_mark, replay_events = snapshot

        # Optional test hook invoked between Step C and Step D (after H is read
        # and replay is fetched, before buffered live events are drained).
        after_replay_hook: Callable[[], Any] | None = getattr(
            websocket.app.state, "ws_after_replay_hook", None
        )
        if after_replay_hook is not None:
            hook_res = after_replay_hook()
            if asyncio.iscoroutine(hook_res):
                await hook_res

        last_sent = since_seq
        for event in replay_events:
            seq = int(event["seq"])
            if seq > last_sent:
                await send_locked(event)
                last_sent = seq

        # Ensure watermark floor so duplicate buffered events <= H are skipped
        # while still recovering if any seq in (last_sent, H] wasn't sent.
        watermark = max(last_sent, high_water_mark)

        # STEP D: Drain buffered live events, sort, deduplicate, and flush > H.
        buffered_balls: list[dict[str, Any]] = []
        buffered_controls: list[dict[str, Any]] = []
        while not handle.queue.empty():
            item = handle.queue.get_nowait()
            if item.get("type") == "ball":
                buffered_balls.append(item)
            else:
                buffered_controls.append(item)

        buffered_balls.sort(key=lambda item: int(item["seq"]))
        seen_seqs: set[int] = set()
        for item in buffered_balls:
            seq = int(item["seq"])
            if seq <= watermark or seq <= last_sent or seq in seen_seqs:
                continue
            seen_seqs.add(seq)
            async with send_lock:
                last_sent = await _send_ball_with_gap_recovery(
                    websocket=websocket,
                    msg=item,
                    last_sent=last_sent,
                    match_id=match_id,
                    match_code=match_code,
                    session_factory=session_factory,
                )

        for ctrl in buffered_controls:
            ctrl_type = ctrl.get("type")
            if ctrl_type == "_resync":
                async with send_lock:
                    last_sent = await _resync_from_db(
                        websocket=websocket,
                        last_sent=last_sent,
                        match_id=match_id,
                        match_code=match_code,
                        session_factory=session_factory,
                    )
            elif ctrl_type in {
                "prediction_settled",
                "leaderboard_update",
                "chat_message",
                "ai_commentary",
                "ai_innings_summary",
            }:
                await send_locked(ctrl)

        if handle.overflowed:
            try:
                await send_locked(
                    {
                        "type": "error",
                        "code": "slow_consumer",
                        "recoverable": True,
                        "detail": "client too slow; reconnect with last received seq",
                    }
                )
            except Exception:
                pass
            await websocket.close(code=1008)
            return

        # STEP E & F: Live delivery + gap recovery + heartbeat.
        async def _sender_loop() -> None:
            nonlocal last_sent
            heartbeat_interval = float(
                getattr(
                    websocket.app.state,
                    "ws_heartbeat_interval",
                    HEARTBEAT_INTERVAL_SECONDS,
                )
            )
            while True:
                if handle.overflowed:
                    try:
                        await send_locked(
                            {
                                "type": "error",
                                "code": "slow_consumer",
                                "recoverable": True,
                                "detail": "client too slow; reconnect with last received seq",
                            }
                        )
                    except Exception:
                        pass
                    await websocket.close(code=1008)
                    return

                get_task = asyncio.create_task(handle.queue.get())
                close_task = asyncio.create_task(handle.close_event.wait())
                try:
                    done, pending = await asyncio.wait(
                        {get_task, close_task},
                        timeout=heartbeat_interval,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                except asyncio.CancelledError:
                    get_task.cancel()
                    close_task.cancel()
                    await asyncio.gather(get_task, close_task, return_exceptions=True)
                    raise

                for p in pending:
                    p.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

                if close_task in done:
                    if handle.overflowed:
                        try:
                            await send_locked(
                                {
                                    "type": "error",
                                    "code": "slow_consumer",
                                    "recoverable": True,
                                    "detail": "client too slow; reconnect with last received seq",
                                }
                            )
                        except Exception:
                            pass
                        await websocket.close(code=1008)
                    return

                if not done:
                    await send_locked({"type": "ping"})
                    continue

                item = get_task.result()
                item_type = item.get("type")
                if item_type == "ball":
                    async with send_lock:
                        last_sent = await _send_ball_with_gap_recovery(
                            websocket=websocket,
                            msg=item,
                            last_sent=last_sent,
                            match_id=match_id,
                            match_code=match_code,
                            session_factory=session_factory,
                        )
                elif item_type == "_resync":
                    async with send_lock:
                        last_sent = await _resync_from_db(
                            websocket=websocket,
                            last_sent=last_sent,
                            match_id=match_id,
                            match_code=match_code,
                            session_factory=session_factory,
                        )
                elif item_type == "_status":
                    status_msg = {
                        "type": "status",
                        "live": bool(item.get("live", False)),
                    }
                    if "recoverable" in item:
                        status_msg["recoverable"] = bool(item["recoverable"])
                    if "detail" in item:
                        status_msg["detail"] = item["detail"]
                    await send_locked(status_msg)
                elif item_type in {
                    "prediction_settled",
                    "leaderboard_update",
                    "chat_message",
                    "ai_commentary",
                    "ai_innings_summary",
                }:
                    await send_locked(item)

        async def _receiver_loop() -> None:
            while True:
                raw = await websocket.receive_text()
                if raw == "ping":
                    await send_locked({"type": "pong"})
                    continue
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("type") == "ping":
                    await send_locked({"type": "pong"})

        sender_task = asyncio.create_task(_sender_loop())
        receiver_task = asyncio.create_task(_receiver_loop())
        try:
            _, pending = await asyncio.wait(
                {sender_task, receiver_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            # Propagate non-disconnect errors if any occurred cleanly
            for task in (sender_task, receiver_task):
                if not task.cancelled():
                    exc = task.exception()
                    if exc is not None and not isinstance(
                        exc, (WebSocketDisconnect, asyncio.CancelledError)
                    ):
                        raise exc
        finally:
            for task in (sender_task, receiver_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(sender_task, receiver_task, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning(
            "WebSocket connection error on match '%s' (%s).",
            match_code,
            type(exc).__name__,
        )
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        if handle is not None:
            await hub.unregister_client(handle)
