# Krikbuzz Live

**Krikbuzz Live** is a production-oriented, real-time cricket match centre. When
complete, users will be able to follow live scores, receive ball-by-ball updates,
read AI-generated commentary, predict runs for upcoming overs, chat with other
fans in real time, view prediction leaderboards and ask AI questions about match
statistics.

The project is built incrementally, phase by phase. **This repository currently
contains Phase 1 only: the project foundation and environment setup.**

---

## 1. Project Overview

Phase 1 establishes a clean, maintainable and scalable foundation:

- A structured FastAPI backend with environment-based configuration.
- SQLAlchemy 2.x connectivity to PostgreSQL (engine, session factory, reusable
  request-scoped session dependency). No domain tables yet; those are designed in
  Phase 2.
- An asynchronous Redis client with a connection manager wired into the
  application startup/shutdown lifecycle.
- A health endpoint (`GET /api/health`) returning exactly `{"status": "ok"}`.
- A React (Vite) frontend with React Router, Bootstrap, Axios and a reusable
  layout plus home page.
- Docker Compose management of PostgreSQL and Redis with health checks and
  persistent storage.
- Initial backend tests covering the health endpoint, application
  initialisation and infrastructure connectivity.

Future phases (not implemented yet): domain models and migrations, match
simulation, scoreboard calculation, WebSockets and Pub/Sub, predictions, fan
chat, AI commentary and leaderboard features, authentication.

---

## 2. Technology Stack

| Area | Technology |
| --- | --- |
| Frontend | React 18, Vite, JavaScript, React Router, Bootstrap 5, Axios |
| Backend | Python, FastAPI, Pydantic (pydantic-settings), SQLAlchemy 2.x |
| Database driver | Psycopg 3 (`postgresql+psycopg://` URLs) |
| Database | PostgreSQL 16 |
| Cache / messaging | Redis 7 (async client via `redis.asyncio`) |
| Development infrastructure | Docker, Docker Compose, Git |

---

## 3. Architecture Overview

```
┌────────────────────┐         HTTP (Axios)          ┌────────────────────┐
│  React + Vite      │  ───────────────────────────► │  FastAPI           │
│  (frontend)        │   GET /api/health             │  (backend)         │
└────────────────────┘                               └─────────┬──────────┘
                                                               │
                                        ┌──────────────────────┼───────────────┐
                                        │                      │               │
                                 ┌──────▼──────┐       ┌───────▼─────┐   ┌─────▼─────┐
                                 │ PostgreSQL  │       │    Redis    │   │ (Phase 2+)│
                                 │ (domain     │       │ (async      │   │ WebSockets│
                                 │  data)      │       │  client)    │   │ etc.)     │
                                 └─────────────┘       └─────────────┘   └───────────┘
```

- The **backend** is a single FastAPI service organised into `core`
  (configuration/logging), `api` (routers), `db` (engine/sessions), `services`
  (Redis manager today, domain services later), and in Phase 2 `models`
  (SQLAlchemy tables) and `schemas` (Pydantic request/response models).
- PostgreSQL and Redis run as Docker containers on the local machine; the
  backend and frontend run locally during development and connect over
  loopback.
- Redis is consumed through an **asynchronous** client (`redis.asyncio`) so the
  later WebSocket/Pub/Sub phases reuse the same connection lifecycle.
- The database session dependency is synchronous SQLAlchemy 2.x: FastAPI runs
  sync dependencies and routes in a threadpool, which keeps Phase 1 simple
  while leaving the async Redis path in place for real-time work later.

---

## 4. Project Directory Structure

```
krikbuzz-live/                  (repository root)
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py             FastAPI app factory + lifespan wiring
│   │   ├── core/
│   │   │   ├── config.py       Environment-based settings (pydantic-settings)
│   │   │   └── logging.py      Logging configuration
│   │   ├── api/
│   │   │   └── health.py       GET /api/health router
│   │   ├── db/
│   │   │   └── session.py      Engine, session factory, get_db dependency
│   │   └── services/
│   │       └── redis_client.py Async Redis connection manager
│   ├── tests/
│   │   ├── test_health.py      Health endpoint + lifespan tests
│   │   └── test_connectivity.py PostgreSQL/Redis connectivity tests
│   ├── requirements.txt
│   ├── pytest.ini
│   ├── .env.example
│   └── Dockerfile              Ready for later phases
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   └── Layout.jsx      Reusable layout shell (header/content/footer)
│   │   ├── pages/
│   │   │   └── Home.jsx        Home page
│   │   ├── services/
│   │   │   └── api.js          Shared Axios instance
│   │   ├── hooks/
│   │   │   └── useSystemStatus.js  Polls /api/health for status
│   │   ├── App.jsx             Route definitions
│   │   └── main.jsx            Bootstrap CSS + router bootstrap
│   ├── index.html
│   ├── vite.config.js
│   ├── package.json
│   ├── .env.example
│   └── Dockerfile              Ready for later phases
├── docker-compose.yml          PostgreSQL + Redis
├── .gitignore
└── README.md
```

### Responsibility of each major directory

| Directory | Responsibility |
| --- | --- |
| `backend/app/core` | Cross-cutting configuration: settings loaded from the environment, logging setup. Knows nothing about HTTP or domain logic. |
| `backend/app/api` | HTTP surface. Routers translate requests into service calls and return responses. Contains no business rules or SQL. |
| `backend/app/db` | SQLAlchemy engine, session factory and the request-scoped session dependency. Owns connectivity and pooling, not domain logic. |
| `backend/app/services` | Infrastructure and (in later phases) domain services. Currently holds the async Redis connection manager. |
| `backend/app/models`, `backend/app/schemas` | Not created yet. They arrive in Phase 2 with the domain tables (SQLAlchemy models) and Pydantic schemas respectively. Creating empty packages now would violate the project rule against empty modules. |
| `backend/tests` | Automated tests: API behaviour and infrastructure connectivity, with no dependency on production services. |
| `frontend/src/components` | Reusable UI building blocks (layout shell; future shared widgets). |
| `frontend/src/pages` | Route-level screens (home page now, match centre later). |
| `frontend/src/services` | Outbound HTTP access through the shared Axios instance. |
| `frontend/src/hooks` | Reusable React hooks consuming the service layer. |

---

## 5. Prerequisites

- **Git** (2.x or newer)
- **Docker Desktop** (or Docker Engine + Docker Compose v2)
- **Python 3.11+** (3.12/3.13 recommended)
- **Node.js 18+** with npm

Verify installations:

```bash
git --version
docker --version
docker compose version
python --version
node --version
```

---

## 6. Python Environment Setup

From the repository root:

```bash
cd backend
python -m venv .venv
```

Activate it:

- Windows (PowerShell): `.venv\Scripts\Activate.ps1`
- macOS / Linux: `source .venv/bin/activate`

(On PowerShell you may first need
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.)

---

## 7. Backend Installation

With the virtual environment active, from `backend/`:

```bash
pip install -r requirements.txt
```

Create your local environment file:

```bash
cp .env.example .env        # macOS / Linux
copy .env.example .env      # Windows
```

Adjust `DATABASE_URL` and `REDIS_URL` in `backend/.env` only if you changed the
docker-compose credentials or ports.

---

## 8. Frontend Installation

From the repository root:

```bash
cd frontend
npm install
```

Optionally create `frontend/.env` from `frontend/.env.example` if the backend is
not reachable at `http://localhost:8000`.

---

## 9. PostgreSQL and Redis Startup

From the repository root:

```bash
docker compose up -d
```

Check readiness (both should report `healthy`):

```bash
docker compose ps
```

Stop the services with `docker compose down` (data persists in named volumes;
use `docker compose down -v` to delete them deliberately).

Port bindings are restricted to the loopback interface (`127.0.0.1`), so
PostgreSQL and Redis are reachable from this machine only and are not published
to the network. The containers publish host ports `127.0.0.1:55432` and
`127.0.0.1:6390` (mapping to the standard container ports 5432/6379) because
development machines frequently already run a local PostgreSQL or Redis that
occupies 5432/6379. Within the Compose network, services address each other by
service name (`postgres`, `redis`) on the standard ports.

---

## 10. Environment Variable Configuration

All values live in environment variables; `backend/.env` is a local convenience
layer loaded by pydantic-settings. Real `.env` files are git-ignored, and no
credentials appear in code, logs or test output.

### Backend (`backend/.env`)

| Variable | Purpose | Local default |
| --- | --- | --- |
| `APP_NAME` | Application name shown in API metadata | `Krikbuzz Live` |
| `ENVIRONMENT` | Environment label (`development`, `production`, ...) | `development` |
| `DEBUG` | Debug flag for framework diagnostics | `true` |
| `LOG_LEVEL` | Root log verbosity (`INFO`, `DEBUG`, ...) | `INFO` |
| `DATABASE_URL` | SQLAlchemy URL for PostgreSQL via psycopg 3 | `postgresql+psycopg://krikbuzz:krikbuzz@localhost:55432/krikbuzz` |
| `REDIS_URL` | Redis connection URL | `redis://localhost:6390/0` |

### Frontend (`frontend/.env`)

| Variable | Purpose | Local default |
| --- | --- | --- |
| `VITE_API_BASE_URL` | Base URL used by the shared Axios instance | `http://localhost:8000/api` |

For production deployments, change the PostgreSQL and Redis credentials away
from the local development defaults and supply the real values through your
hosting platform's secret management, never through committed files.

---

## 11. Backend Execution Commands

From `backend/` with the virtual environment active:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The interactive API documentation is then available at
`http://localhost:8000/docs`. Startup performs connectivity checks against
PostgreSQL and Redis and fails fast with an explicit error if either is
unreachable.

---

## 12. Frontend Execution Commands

From `frontend/`:

```bash
npm run dev
```

The Vite dev server (by default `http://localhost:5173`) serves the home page,
which displays **Krikbuzz Live**, **Your Real-Time Cricket Match Centre** and
**System Status: Ready** once the backend health check succeeds. A production
bundle can be built with `npm run build` and previewed with `npm run preview`.

---

## 13. API Health Endpoint Testing

With the backend running:

```bash
curl http://localhost:8000/api/health
```

Expected response (HTTP 200):

```json
{"status": "ok"}
```

Alternatively open `http://localhost:8000/api/health` in a browser, or use the
Swagger UI at `http://localhost:8000/docs`.

---

## 14. Test Execution Commands

From `backend/` with the virtual environment active:

```bash
python -m pytest -v
```

What the suite covers:

1. `GET /api/health` returns HTTP 200.
2. The response JSON is exactly `{"status": "ok"}`.
3. The application initialises and its startup/shutdown lifespan completes
   (this exercises the PostgreSQL and Redis startup checks).
4. PostgreSQL connectivity is verified with `SELECT 1`.
5. Redis connectivity is verified with `PING`.

**Local test configuration:** the connectivity tests target the local
docker-compose services on `127.0.0.1` (ports 55432/6390) exactly as during
development. They never touch production infrastructure. If the local
PostgreSQL or Redis container is not running, those tests are skipped with an
explanatory message instead of failing, so the suite remains useful on machines
without Docker.

---

## 15. Common Setup Errors and Solutions

| Symptom | Cause | Solution |
| --- | --- | --- |
| Backend exits at startup with `PostgreSQL is not reachable at startup.` | Compose services not running, wrong `DATABASE_URL` | Run `docker compose up -d` and wait for `docker compose ps` to report `healthy`; compare `DATABASE_URL` with `docker-compose.yml`. |
| Backend exits with `Redis is not reachable at startup.` | Redis container stopped or wrong `REDIS_URL` | Start the containers; confirm `REDIS_URL` port matches the compose mapping. |
| `psycopg.OperationalError: connection refused` | PostgreSQL still initialising or port mismatch | Wait for the health check, verify `127.0.0.1:55432` is the published port. |
| `RuntimeError` about `redis` / `pydantic_settings` missing | Dependencies not installed into the active venv | Re-run `pip install -r requirements.txt` inside `.venv`. |
| PowerShell blocks `Activate.ps1` | Execution policy restriction | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or call `.venv\Scripts\python.exe` directly. |
| Frontend shows *Backend unreachable* | Backend not running or wrong `VITE_API_BASE_URL` | Start uvicorn; set `VITE_API_BASE_URL` in `frontend/.env` and restart the dev server. |
| `npm install` fails behind a proxy | Registry unreachable | Configure the corporate npm proxy/registry settings. |
| `docker compose up` says port already in use | A pre-existing local PostgreSQL/Redis occupies the host ports | The compose file already publishes `127.0.0.1:55432` and `127.0.0.1:6390` to avoid this; if those are taken too, change the host-side mappings (and matching env URLs). |
| Health tests pass but connectivity tests are skipped | Local containers not running | Start them with `docker compose up -d`; the tests run against them by design. |

---

## Phase Boundary (important)

Implemented in Phase 1: application wiring, configuration, database and Redis
connectivity, health endpoint, frontend shell and home page, local
infrastructure orchestration, tests and documentation.

Explicitly **not** implemented: authentication, cricket match simulation,
scoreboard calculations, WebSockets, predictions, fan chat, AI integrations,
leaderboards, domain database tables/migrations, and the `demo` match. Each of
these belongs to a later phase.
