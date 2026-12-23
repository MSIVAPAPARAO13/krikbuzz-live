# System Architecture

Krikbuzz Live is a real-time cricket match centre built with a layered FastAPI backend, PostgreSQL 17 as the authoritative persistence store, Redis 7 for distributed Pub/Sub and atomic sliding-window rate limiting, Google Gemini for optional AI workflows, and a React 18 + Vite + Bootstrap 5 single-page frontend.

## High-Level Component Diagram

```
                        HTTPS / WSS (TLS termination)
                                      │
                        ┌─────────────▼─────────────┐
                        │  Nginx Reverse Proxy      │
                        │  frontend/nginx.conf      │
                        └──┬─────────────────────┬──┘
             Static SPA /  │                     │ /api/* and /ws
           HTML + assets   │                     │
                           ▼                     ▼
                ┌──────────────────┐   ┌───────────────────────┐
                │ React 18 + Vite  │   │ FastAPI + Uvicorn     │
                │ Bootstrap 5 UI   │   │ (backend/app/main.py) │
                └──────────────────┘   └──┬────────┬────────┬──┘
                                          │        │        │
                       SQLAlchemy 2.x     │        │        │ Gemini REST / SDK
                    (SELECT FOR UPDATE)   │        │        │ (timeout & retry bounded)
                                          ▼        │        ▼
                                ┌─────────────┐    │   ┌──────────────────┐
                                │ PostgreSQL  │    │   │ Google Gemini    │
                                │     17      │    │   │ Moderation / AI  │
                                └─────────────┘    │   └──────────────────┘
                                                   │
                                      Redis Pub/Sub & Lua
                                                   ▼
                                         ┌──────────────────┐
                                         │     Redis 7      │
                                         └──────────────────┘

Dedicated Worker (optional profile, never started inside FastAPI lifespan):
  python -m app.services.simulator ──► pg_try_advisory_lock ──► ScoringService ──► DB + Redis
```

## Backend Layering

The backend (`backend/app/`) enforces strict separation of concerns:

- **API Routers (`backend/app/api/`)**: HTTP and WebSocket transport only. Validates inputs with Pydantic schemas, enforces auth/role dependencies (`deps.py`), maps domain exceptions to HTTP status codes, and formats public responses without exposing internal secrets or database IDs unnecessarily.
- **Services (`backend/app/services/`)**: Business logic, transaction boundaries, row locking (`SELECT FOR UPDATE`), Redis Pub/Sub orchestration, prediction settlement, rate limiting, and AI integration.
- **Repositories (`backend/app/repositories/`)**: Encapsulated SQLAlchemy 2.x queries without business decisions.
- **Models & Schemas (`backend/app/models/`, `backend/app/schemas/`)**: Ten PostgreSQL tables managed via Alembic (`k2_phase2_initial`) and strict Pydantic v2 DTOs (`extra="forbid"` on mutating payloads).

## Source-of-Truth & Real-Time Guarantees

- **PostgreSQL is the single source of truth** for matches, innings, deliveries, penalty events, over predictions, leaderboard points, and approved chat messages.
- **Sequence allocation** for match balls uses `SELECT ... FOR UPDATE` on the parent `matches` row so concurrent scorers/simulators receive strictly monotonic `sequence_no` values and roll back sequence counters cleanly if an insert fails.
- **Redis Pub/Sub is ephemeral transport**: balls and chat messages commit in PostgreSQL *before* publishing to Redis (`krikbuzz:match:{external_code}:balls`). If Redis publishing fails, the committed database record is preserved and clients recover missed events from PostgreSQL via `/ws?matchId={code}&since={seq}` replay and `GET /api/matches/{code}/balls?since={seq}`.
- **Dedicated Simulator Worker**: `app.services.simulator` runs as an isolated worker protected by PostgreSQL session-level `pg_try_advisory_lock` keyed deterministically per match (`advisory_lock_key(match_code)`).

## Frontend Architecture

The frontend (`frontend/src/`) uses React 18, React Router v6, Bootstrap 5 (no Tailwind CSS), Axios (`services/api.js`), React Context (`AuthContext.jsx`), and a bounded WebSocket hook (`useMatchWebSocket.js`) tracking `lastSequenceRef` per match for deduplicated reconnect replay.
