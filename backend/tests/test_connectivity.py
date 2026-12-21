"""Infrastructure connectivity tests (local development services only).

These tests target the local docker-compose PostgreSQL and Redis instances.
If those services are not running, the tests skip with a clear reason instead
of failing, so they never depend on external production infrastructure.
"""

import redis.asyncio as aioredis

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.db.database import engine


def test_database_connectivity():
    try:
        with engine.connect() as connection:
            result = connection.execute(text("SELECT 1"))
            assert result.scalar_one() == 1
    except DBAPIError as exc:
        pytest.skip(f"Local PostgreSQL is not reachable; start it with docker compose up -d. ({exc.orig})")


async def test_redis_connectivity():
    settings = get_settings()
    client = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        assert await client.ping() is True
    except Exception as exc:
        pytest.skip(f"Local Redis is not reachable; start it with docker compose up -d. ({exc})")
    finally:
        await client.aclose()
