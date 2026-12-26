# Krikbuzz Live — Architecture

This repository keeps its full architectural documentation in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick Overview

- **Backend (`backend/`)**: Python 3.12 + FastAPI + SQLAlchemy 2.x (`psycopg` 3) + Alembic (`k2_phase2_initial`), enforcing Argon2id + HS256 JWT authentication, database-backed RBAC, `SELECT ... FOR UPDATE` sequence allocation, and allowlisted AI queries.
- **Database (`PostgreSQL 17` / Neon)**: Authoritative store for all 10 tables (`users`, `teams`, `players`, `matches`, `match_teams`, `match_players`, `innings`, `balls`, `predictions`, `chat_messages`), generated cricket columns, soft-delete enforcement triggers, and deferred integrity constraints.
- **Messaging & Rate Limiting (`Redis 7` / Upstash)**: Ephemeral Redis Pub/Sub real-time fan-out (`krikbuzz:match:{external_code}:balls`), bounded `CommentaryWorker` dispatch queue, and atomic Lua sliding-window rate limiters.
- **Frontend (`frontend/`)**: React 18 + Vite + React Router v6 + Bootstrap 5 (no Tailwind CSS) + `MatchWebSocketClient` with PostgreSQL sequence-based replay recovery (`/ws?matchId={external_code}&since={seq}`).
- **AI (`Google Gemini`, backend-only)**: Fail-closed chat moderation, non-blocking delivery commentary & innings summary highlights, and grounded Ask Match Q&A.

## Detailed Documentation

- **Full System Architecture & 100,000-Fan Scaling Analysis**: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **PostgreSQL Schema & Constraints**: [docs/DATABASE.md](docs/DATABASE.md)
- **REST & WebSocket Contracts**: [docs/API_REFERENCE.md](docs/API_REFERENCE.md)
- **Real-Time Pub/Sub & Replay Protocol**: [docs/REALTIME_WEBSOCKETS.md](docs/REALTIME_WEBSOCKETS.md)
- **AI Moderation, Commentary & Grounding**: [docs/AI_INTEGRATION.md](docs/AI_INTEGRATION.md)
- **Authentication & Security**: [docs/AUTHENTICATION_AND_SECURITY.md](docs/AUTHENTICATION_AND_SECURITY.md)
