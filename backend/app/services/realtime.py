"""Redis Pub/Sub publisher, shared process-level subscriber, and WebSocket hub.

Architecture:
- PostgreSQL remains the authoritative event store; Redis Pub/Sub is a
  low-latency fan-out bus only.
- ``SyncRedisBallPublisher`` maintains a single reusable synchronous Redis
  connection pool for synchronous scoring flows (``ScoringService`` in
  FastAPI worker threads or the standalone ``simulator.py`` worker), avoiding
  new connections per ball.
- ``RealtimeHub`` runs one shared ``redis.asyncio`` Pub/Sub listener task per
  application process, subscribes only to channels with active local WebSocket
  clients, handles reconnects with bounded backoff, and broadcasts into bounded
  per-client ``asyncio.Queue`` buffers for slow-client protection.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any

import redis
import redis.asyncio as aioredis
from fastapi import WebSocket

from app.core.config import get_settings
from app.services.redis_client import RedisConnectionManager

logger = logging.getLogger(__name__)

DEFAULT_CHANNEL_PREFIX = "krikbuzz"
DEFAULT_MAX_CLIENT_QUEUE = 256


class RealtimeUnavailableError(RuntimeError):
    """Raised when the Redis real-time subscription layer is unavailable."""


def ball_channel(external_code: str, prefix: str = DEFAULT_CHANNEL_PREFIX) -> str:
    """Return the canonical Redis Pub/Sub channel name for a match."""
    return f"{prefix}:match:{external_code}:balls"


def _match_code_from_channel(channel: str, prefix: str = DEFAULT_CHANNEL_PREFIX) -> str | None:
    head = f"{prefix}:match:"
    tail = ":balls"
    if channel.startswith(head) and channel.endswith(tail):
        return channel[len(head) : -len(tail)]
    return None


class SyncRedisBallPublisher:
    """Thread-safe, connection-pooled synchronous Redis publisher."""

    def __init__(self, redis_url: str, channel_prefix: str = DEFAULT_CHANNEL_PREFIX) -> None:
        self._url = redis_url
        self._channel_prefix = channel_prefix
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

    def publish(self, external_code: str, payload: dict[str, Any]) -> bool:
        """Publish a committed ball payload; never raises on Redis failure."""
        channel = ball_channel(external_code, self._channel_prefix)
        try:
            body = json.dumps(payload, separators=(",", ":"))
            self._get_client().publish(channel, body)
            return True
        except Exception as exc:
            # Never log connection URLs or credentials.
            logger.warning(
                "Redis publish failed for match '%s' (%s); PostgreSQL commit preserved.",
                external_code,
                type(exc).__name__,
            )
            return False

    def close(self) -> None:
        """Close the pooled Redis client cleanly."""
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None


sync_ball_publisher = SyncRedisBallPublisher(get_settings().redis_url)


class _PreparedPayload(dict):
    """dict subclass caching one JSON serialization across all fan sockets."""

    __slots__ = ("raw_json",)

    def __init__(self, data: dict[str, Any], raw_json: str | None = None) -> None:
        super().__init__(data)
        self.raw_json = raw_json


@dataclass(eq=False)
class ClientHandle:
    """Bounded per-WebSocket outbound queue and disconnect signal."""

    match_code: str
    websocket: WebSocket
    max_queue_size: int = DEFAULT_MAX_CLIENT_QUEUE
    queue: asyncio.Queue[dict[str, Any]] = field(init=False)
    close_event: asyncio.Event = field(default_factory=asyncio.Event, init=False)
    overflowed: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.queue = asyncio.Queue(maxsize=self.max_queue_size)

    def enqueue(self, item: dict[str, Any]) -> bool:
        """Push an item without blocking; flag overflow on slow consumers."""
        if self.overflowed:
            return False
        try:
            self.queue.put_nowait(item)
            return True
        except asyncio.QueueFull:
            self.overflowed = True
            self.close_event.set()
            return False


class RealtimeHub:
    """Process-level Redis Pub/Sub subscriber and local WebSocket manager."""

    def __init__(
        self,
        redis_manager: RedisConnectionManager,
        *,
        channel_prefix: str = DEFAULT_CHANNEL_PREFIX,
        max_queue_size: int = DEFAULT_MAX_CLIENT_QUEUE,
        reconnect_base_delay: float = 0.2,
        reconnect_max_delay: float = 2.0,
        subscribe_timeout: float = 5.0,
    ) -> None:
        self._redis = redis_manager
        self._channel_prefix = channel_prefix
        self._max_queue_size = max_queue_size
        self._reconnect_base_delay = reconnect_base_delay
        self._reconnect_max_delay = reconnect_max_delay
        self._subscribe_timeout = subscribe_timeout

        self._lock = asyncio.Lock()
        self._connections: dict[str, set[ClientHandle]] = {}
        self._subscribed_channels: set[str] = set()
        self._sub_confirmations: dict[str, asyncio.Event] = {}
        self._pubsub: aioredis.client.PubSub | None = None
        self._subscriber_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._ready_event = asyncio.Event()
        self._wakeup_event = asyncio.Event()
        self._is_healthy = False
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def is_healthy(self) -> bool:
        return self._is_healthy

    @property
    def subscriber_running(self) -> bool:
        return self._subscriber_task is not None and not self._subscriber_task.done()

    def connection_count(self, match_code: str | None = None) -> int:
        if match_code is None:
            return sum(len(handles) for handles in self._connections.values())
        return len(self._connections.get(match_code, ()))

    async def start(self) -> None:
        """Start the single process-level subscriber task (idempotent)."""
        async with self._lock:
            if self.subscriber_running:
                return
            self._loop = asyncio.get_running_loop()
            self._stop_event.clear()
            self._ready_event.clear()
            self._subscriber_task = asyncio.create_task(
                self._subscriber_loop(),
                name=f"redis-pubsub-{self._channel_prefix}",
            )
        try:
            await asyncio.wait_for(self._ready_event.wait(), timeout=self._subscribe_timeout)
        except asyncio.TimeoutError:
            logger.warning("Redis Pub/Sub subscriber did not become ready within %.1fs.", self._subscribe_timeout)

    async def stop(self) -> None:
        """Stop the subscriber task and release Pub/Sub resources cleanly."""
        self._stop_event.set()
        self._wakeup_event.set()
        async with self._lock:
            task = self._subscriber_task
            self._subscriber_task = None
            pubsub = self._pubsub
            self._pubsub = None
            self._is_healthy = False
            self._subscribed_channels.clear()
            self._sub_confirmations.clear()
            for handles in self._connections.values():
                for handle in handles:
                    handle.close_event.set()

        if pubsub is not None:
            try:
                await pubsub.aclose()
            except Exception:
                pass
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def publish_ball(self, external_code: str, payload: dict[str, Any]) -> bool:
        """Publish a ball payload asynchronously using the shared Redis client."""
        channel = ball_channel(external_code, self._channel_prefix)
        try:
            body = json.dumps(payload, separators=(",", ":"))
            await self._redis.client.publish(channel, body)
            return True
        except Exception as exc:
            logger.warning(
                "Async Redis publish failed for match '%s' (%s).",
                external_code,
                type(exc).__name__,
            )
            return False

    async def register_client(self, match_code: str, websocket: WebSocket) -> ClientHandle:
        """Register a WebSocket client and ensure its Redis channel is subscribed."""
        if not self.subscriber_running:
            await self.start()

        channel = ball_channel(match_code, self._channel_prefix)
        handle = ClientHandle(
            match_code=match_code,
            websocket=websocket,
            max_queue_size=self._max_queue_size,
        )
        confirm_event: asyncio.Event | None = None

        async with self._lock:
            if not self._is_healthy:
                raise RealtimeUnavailableError("Redis subscriber is currently disconnected")
            self._connections.setdefault(match_code, set()).add(handle)
            if channel not in self._subscribed_channels:
                confirm_event = self._sub_confirmations.setdefault(channel, asyncio.Event())
            else:
                confirm_event = self._sub_confirmations.get(channel)
            self._wakeup_event.set()

        if confirm_event is not None and not confirm_event.is_set():
            try:
                await asyncio.wait_for(confirm_event.wait(), timeout=self._subscribe_timeout)
            except asyncio.TimeoutError as exc:
                await self.unregister_client(handle)
                raise RealtimeUnavailableError("Timed out awaiting Redis subscription") from exc

        logger.info(
            "WebSocket registered for match '%s' (local_clients=%d)",
            match_code,
            self.connection_count(match_code),
        )
        return handle

    async def unregister_client(self, handle: ClientHandle) -> None:
        """Remove a client and mark channel for unsubscribe when empty."""
        channel = ball_channel(handle.match_code, self._channel_prefix)
        async with self._lock:
            handles = self._connections.get(handle.match_code)
            if handles is not None:
                handles.discard(handle)
                if not handles:
                    self._connections.pop(handle.match_code, None)
                    self._sub_confirmations.pop(channel, None)
                    self._wakeup_event.set()
        logger.info(
            "WebSocket unregistered for match '%s' (local_clients=%d)",
            handle.match_code,
            self.connection_count(handle.match_code),
        )

    def _broadcast_local(
        self,
        match_code: str,
        payload: dict[str, Any],
        *,
        raw_json: str | None = None,
    ) -> None:
        """Fan out a payload to local clients watching ``match_code``."""
        handles = list(self._connections.get(match_code, ()))
        if not handles:
            return
        if isinstance(payload, _PreparedPayload):
            prepared = payload
        else:
            serialized = raw_json if raw_json is not None else json.dumps(payload, separators=(",", ":"))
            prepared = _PreparedPayload(payload, serialized)
        for handle in handles:
            if not handle.enqueue(prepared):
                logger.warning(
                    "Disconnecting slow WebSocket client on match '%s' (queue limit=%d).",
                    match_code,
                    handle.max_queue_size,
                )
                group = self._connections.get(match_code)
                if group is not None:
                    group.discard(handle)

    def _notify_all_clients(self, control_payload: dict[str, Any]) -> None:
        """Push a control message (_status / _resync) to all active clients."""
        for match_code in list(self._connections.keys()):
            self._broadcast_local(match_code, control_payload, raw_json="")

    async def force_disconnect_pubsub_for_test(self) -> None:
        """Test helper: drop the underlying Pub/Sub socket to exercise reconnect recovery."""
        pubsub = self._pubsub
        if pubsub is not None:
            try:
                await pubsub.aclose()
            except Exception:
                pass

    async def _sync_subscriptions(self, pubsub: aioredis.client.PubSub) -> None:
        """Reconcile Pub/Sub subscriptions solely from the subscriber loop task."""
        async with self._lock:
            desired = {
                ball_channel(code, self._channel_prefix)
                for code in self._connections.keys()
            }
            to_sub = sorted(desired - self._subscribed_channels)
            to_unsub = sorted(self._subscribed_channels - desired)
            for ch in to_sub:
                self._sub_confirmations.setdefault(ch, asyncio.Event())

        if to_sub:
            await pubsub.subscribe(*to_sub)
            async with self._lock:
                self._subscribed_channels.update(to_sub)
        if to_unsub:
            await pubsub.unsubscribe(*to_unsub)
            async with self._lock:
                self._subscribed_channels.difference_update(to_unsub)

    async def _subscriber_loop(self) -> None:
        """Single shared Redis Pub/Sub reader loop with reconnect + resubscribe."""
        backoff = self._reconnect_base_delay
        was_disconnected = False

        while not self._stop_event.is_set():
            pubsub: aioredis.client.PubSub | None = None
            try:
                await self._redis.client.ping()
                pubsub = self._redis.client.pubsub(ignore_subscribe_messages=False)

                async with self._lock:
                    self._subscribed_channels.clear()
                    self._pubsub = pubsub
                    self._is_healthy = True

                await self._sync_subscriptions(pubsub)
                self._ready_event.set()
                backoff = self._reconnect_base_delay
                if was_disconnected:
                    logger.info("Redis Pub/Sub reconnected; triggering client resync.")
                    self._notify_all_clients({"type": "_status", "live": True})
                    self._notify_all_clients({"type": "_resync"})
                    was_disconnected = False

                idle_polls = 0
                while not self._stop_event.is_set():
                    await self._sync_subscriptions(pubsub)
                    if not self._subscribed_channels:
                        self._wakeup_event.clear()
                        if not self._connections:
                            try:
                                await asyncio.wait_for(self._wakeup_event.wait(), timeout=0.25)
                            except asyncio.TimeoutError:
                                idle_polls += 1
                                if idle_polls >= 8:
                                    idle_polls = 0
                                    await self._redis.client.ping()
                            continue
                        await self._sync_subscriptions(pubsub)
                        if not self._subscribed_channels:
                            continue

                    message = await pubsub.get_message(
                        ignore_subscribe_messages=False,
                        timeout=0.25,
                    )
                    if message is None:
                        if self._subscribed_channels and (
                            pubsub.connection is None or not pubsub.connection.is_connected
                        ):
                            raise ConnectionError("Redis Pub/Sub connection lost")
                        idle_polls += 1
                        if idle_polls >= 8:
                            idle_polls = 0
                            await self._redis.client.ping()
                        continue
                    idle_polls = 0
                    msg_type = message.get("type")
                    if msg_type == "subscribe":
                        ch = message.get("channel")
                        if isinstance(ch, str):
                            evt = self._sub_confirmations.get(ch)
                            if evt is not None:
                                evt.set()
                    elif msg_type == "message":
                        ch = message.get("channel")
                        raw = message.get("data")
                        if not isinstance(ch, str) or not isinstance(raw, str):
                            continue
                        try:
                            payload = json.loads(raw)
                        except json.JSONDecodeError:
                            logger.warning("Ignoring malformed JSON message on channel '%s'.", ch)
                            continue
                        match_code = _match_code_from_channel(ch, self._channel_prefix)
                        if match_code and isinstance(payload, dict):
                            self._broadcast_local(match_code, payload, raw_json=raw)

            except asyncio.CancelledError:
                break
            except Exception as exc:
                was_disconnected = True
                logger.warning("Redis Pub/Sub subscriber error (%s); reconnecting.", type(exc).__name__)
                async with self._lock:
                    self._is_healthy = False
                    self._pubsub = None
                    self._subscribed_channels.clear()
                self._ready_event.set()
                self._notify_all_clients(
                    {
                        "type": "_status",
                        "live": False,
                        "recoverable": True,
                        "detail": "live stream reconnecting",
                    }
                )
            finally:
                if pubsub is not None:
                    try:
                        await pubsub.aclose()
                    except Exception:
                        pass

            if not self._stop_event.is_set():
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, self._reconnect_max_delay)
