"""Asynchronous Redis connection manager.

redis-py's asyncio client is used so later phases (WebSockets, Pub/Sub,
caching) can share a single connection lifecycle. In Phase 1 the manager only
connects on startup, exposes the client and closes it on shutdown.
"""

import logging

import redis.asyncio as aioredis

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class RedisConnectionManager:
    """Owns the lifecycle of the application-wide async Redis client."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._client: aioredis.Redis | None = None

    @property
    def client(self) -> aioredis.Redis:
        """Return the shared client, creating it lazily if needed."""
        if self._client is None:
            self._client = aioredis.from_url(
                self._url,
                encoding="utf-8",
                decode_responses=True,
            )
        return self._client

    async def connect(self) -> None:
        """Create the client and verify connectivity with PING."""
        await self.client.ping()

    async def close(self) -> None:
        """Close the client and release the connection pool."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None


redis_manager = RedisConnectionManager(get_settings().redis_url)
