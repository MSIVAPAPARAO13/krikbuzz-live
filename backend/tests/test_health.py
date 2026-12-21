"""Tests for the /api/health endpoint and application initialisation."""

import httpx
import pytest

from app.main import app


async def test_health_returns_http_200():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/health")
    assert response.status_code == 200


async def test_health_response_body_is_exactly_status_ok():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/health")
    assert response.json() == {"status": "ok"}


async def test_application_initialises_and_runs_full_lifespan():
    """The app must build and its startup/shutdown lifespan must succeed.

    Running the lifespan exercises the PostgreSQL and Redis connectivity
    checks against the local docker-compose services, so those services must
    be up for this test (see conftest module docstring).
    """
    async with app.router.lifespan_context(app):
        pass
