"""Infrastructure connectivity tests (local development services only).

These tests target the local docker-compose PostgreSQL and Redis instances.
If those services are not running, the tests skip with a clear reason instead
of failing, so they never depend on external production infrastructure.
"""

import logging

import redis.asyncio as aioredis
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings, get_settings
from app.db.database import build_database_url, engine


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


def test_database_config_valid_individual_vars():
    s = Settings(
        _env_file=None,
        db_host="db.internal",
        db_port=5432,
        db_name="krikbuzz",
        db_user="postgres",
        db_password="p@ss:word/123",
    )
    url = s.effective_database_url()
    parsed = make_url(url)
    assert parsed.drivername == "postgresql+psycopg"
    assert parsed.host == "db.internal"
    assert parsed.port == 5432
    assert parsed.database == "krikbuzz"
    assert parsed.password == "p@ss:word/123"
    assert "Settings(<redacted>)" == repr(s)


def test_database_config_valid_database_url_and_render_scheme():
    s1 = Settings(
        _env_file=None,
        db_password=None,
        database_url="postgresql+psycopg://appuser:secret@pg.example.com:5432/krikbuzz",
    )
    assert s1.effective_database_url().startswith("postgresql+psycopg://")

    # Render provides postgres:// or postgresql:// without +psycopg; normalized cleanly.
    s2 = Settings(
        _env_file=None,
        db_password="",
        db_port="",
        database_url="postgres://renderuser:secret@dpg-xyz.oregon-postgres.render.com/krikbuzz_prod",
    )
    u2 = make_url(s2.effective_database_url())
    assert u2.drivername == "postgresql+psycopg"
    assert u2.host == "dpg-xyz.oregon-postgres.render.com"
    assert u2.database == "krikbuzz_prod"


def test_database_config_missing_db_password_and_empty_port_without_url():
    s_missing = Settings(_env_file=None, db_password=None, database_url=None)
    with pytest.raises(RuntimeError, match="No database configuration"):
        s_missing.effective_database_url()

    s_empty_pw = Settings(_env_file=None, db_password="   ", database_url=None)
    with pytest.raises(RuntimeError, match="No database configuration"):
        s_empty_pw.effective_database_url()

    s_empty_port = Settings(
        _env_file=None,
        db_host="localhost",
        db_port="",
        db_name="krikbuzz",
        db_user="postgres",
        db_password="secret-password",
    )
    with pytest.raises(ValueError, match="DB_PORT"):
        s_empty_port.effective_database_url()


def test_database_config_malformed_urls_rejected_without_leaking_secrets(caplog, monkeypatch):
    secret = "SuperSecretRenderPass!99"
    malformed_cases = [
        f"postgresql+psycopg://postgres:{secret}@dpg-123:/krikbuzz",
        f"postgresql://postgres:{secret}@host:/db",
        f"postgresql+psycopg://postgres:{secret}@host:abc/krikbuzz",
        f"postgresql+psycopg://postgres:{secret}@host:99999/krikbuzz",
        f"postgresql+psycopg://postgres:un@encoded:{secret}@host:5432/krikbuzz",
        f"postgresql+psycopg://postgres:{secret}@:5432/krikbuzz",
        f"postgresql+psycopg://postgres:{secret}@host:5432/",
        f"mysql://postgres:{secret}@host:3306/krikbuzz",
    ]
    for bad_url in malformed_cases:
        s = Settings(_env_file=None, db_password=None, database_url=bad_url)
        with pytest.raises(ValueError) as exc_info:
            s.effective_database_url()
        msg = str(exc_info.value)
        assert secret not in msg
        assert bad_url not in msg

    # Verify database startup helper also logs cleanly without leaking secrets
    bad_settings = Settings(
        _env_file=None,
        db_password=None,
        database_url=f"postgresql+psycopg://postgres:{secret}@dpg-render:/krikbuzz",
    )
    monkeypatch.setattr("app.db.database.settings", bad_settings)
    with caplog.at_level(logging.ERROR, logger="app.db.database"):
        with pytest.raises(RuntimeError) as db_exc:
            build_database_url()
        assert secret not in str(db_exc.value)
        assert secret not in caplog.text
