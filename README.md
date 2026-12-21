# Krikbuzz Live

**Krikbuzz Live** is a production-oriented, real-time cricket match centre. When
complete, users will be able to follow live scores, receive ball-by-ball
updates, read AI-generated commentary, predict runs for upcoming overs, chat
with other fans in real time, view prediction leaderboards and ask AI questions
about match statistics.

The project is built incrementally, phase by phase. **This repository currently
contains Phase 1 only: project foundation plus PostgreSQL (Docker), SQLAlchemy
2.x and FastAPI database connectivity.**

---

## 1. Project Overview

Phase 1 establishes a clean, maintainable and scalable foundation:

- A structured FastAPI backend with environment-based configuration.
- SQLAlchemy 2.x connectivity to PostgreSQL 17 running in Docker: engine,
  session factory, reusable request-scoped session dependency and a startup
  connectivity probe (`SELECT 1`). No domain tables yet; the schema is designed
  in a later phase.
- An asynchronous Redis client with a connection manager wired into the
  application startup/shutdown lifecycle.
- A health endpoint (`GET /api/health`) returning exactly `{"status": "ok"}`.
- A React (Vite) frontend with React Router, Bootstrap, Axios and a reusable
  layout plus home page.
- Docker Compose management of PostgreSQL 17 and Redis with health checks,
  persistent storage and an explicit network.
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
| Database | PostgreSQL 17 (official `postgres:17-alpine` image) |
| Cache / messaging | Redis 7 (async client via `redis.asyncio`) |
| Development infrastructure | Docker, Docker Compose, Git |

---

## 3. PostgreSQL Architecture

```
┌────────────────────┐      HTTP (Axios)       ┌──────────────────────┐
│  React + Vite       │ ──────────────────────► │  FastAPI (uvicorn)   │
│  (frontend)         │  GET /api/health        │        │             │
└────────────────────┘                          │        │ get_db()    │
                                                │        ▼             │
                                                │  SQLAlchemy Session  │
                                                │        │             │
                                                │        ▼             │
                                                │  Engine + Pool       │
                                                │  (psycopg 3 driver)  │
                                                └────────┬─────────────┘
                                                         │ SQL over TCP
                                             ┌───────────▼────────────┐
                                             │ Docker container        │
                                             │ krikbuzz-postgres       │
                                             │ postgres:17-alpine      │
                                             │ volume postgres_data    │
                                             └────────────────────────┘
                                             ┌───────────┐
                                             │ Redis     │ (cache/messaging)
                                             │ container │
                                             └───────────┘
```

In words:

- PostgreSQL runs as one Docker container with its files in a named volume.
- The FastAPI process runs on your machine and reaches the container through
  the loopback-published port (`127.0.0.1:5432` by default).
- Inside the application, a request handler receives a *Session* from the
  `get_db` dependency; the Session talks SQL through the *Engine's* connection
  pool and the psycopg 3 driver; psycopg 3 opens a TCP connection to
  PostgreSQL and exchanges queries and results.

---

## 4. Docker Configuration Explained

`docker-compose.yml` defines two services, `postgres` and `redis`, attached to
an explicit bridge network `krikbuzz-net` so they can also address each other
by service name inside the Docker network.

PostgreSQL service, line by line:

| Setting | Value | Why |
| --- | --- | --- |
| `image: postgres:17-alpine` | official image, version pinned | reproducible installs; alpine keeps it small |
| `container_name` | `krikbuzz-postgres` | stable name for `docker exec`/`docker inspect` commands |
| `restart: unless-stopped` | policy | auto-restart after daemon reboot or crash, but never resurrect a container you stopped deliberately |
| `POSTGRES_USER: postgres` | env | the PostgreSQL superuser is the default `postgres` user |
| `POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?...}` | env | password is read from the repository-root `.env` file; Compose aborts with a clear message if it is missing, so nothing runs with a silent default credential |
| `POSTGRES_DB: krikbuzz` | env | the `krikbuzz` database is created automatically on first initialisation of the volume |
| `ports: 127.0.0.1:${POSTGRES_PORT:-5432}:5432` | mapping | publishes the container's PostgreSQL port to your machine on loopback only; the host port defaults to 5432 and can be overridden when a native PostgreSQL already occupies it |
| `volumes: postgres_data:/var/lib/postgresql/data` | named volume | data survives container restarts, recreation and `docker compose down`; only `docker compose down -v` deletes it |
| `healthcheck` (`pg_isready -U postgres -d krikbuzz`) | check | Docker polls readiness every 5s; `docker ps` shows `healthy` only when PostgreSQL actually accepts connections |
| `networks: krikbuzz-net` | bridge network | keeps the project's containers on one private network |

The Redis service uses the same pattern (`redis:7-alpine`, append-only
persistence, `redis-cli ping` health check, `redis_data` volume, restart
policy, same network) with a configurable loopback host port defaulting to
6379.

Credentials are never hardcoded: `docker-compose.yml` itself contains no
password, only a required variable reference. The development-only password
lives in the git-ignored root `.env` file.

---

## 5. Prerequisites

- **Git** (2.x or newer)
- **Docker Desktop for Windows** running (the Linux engine must be up before
  any `docker compose` command succeeds)
- **Python 3.11+** (3.12 recommended; use a Windows CPython build, not an
  MSYS2 Python, so binary wheels such as psycopg match)
- **Node.js 18+** with npm

Verify installations (PowerShell):

```powershell
git --version
docker --version
docker compose version
python --version
node --version
```

---

## 6. Environment Variable Configuration

Two `.env` files exist and both real versions are git-ignored:
`.env.example` files are the committed templates.

### Repository root `.env` (Docker Compose)

Create it from the template:

```powershell
Copy-Item .env.example .env
```

Then edit `.env` and set a development-only password:

```dotenv
POSTGRES_PASSWORD=choose-your-dev-password
# Optional port overrides when native services occupy 5432/6379:
# POSTGRES_PORT=5432
# REDIS_PORT=6379
```

Docker Compose reads this file automatically for variable interpolation in
`docker-compose.yml`.

### Backend `backend/.env` (application settings)

Create it from the template:

```powershell
Copy-Item backend\.env.example backend\.env
```

Two equivalent ways to point the backend at PostgreSQL:

1. **Parts (recommended).** Set `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`,
   `DB_PASSWORD`. The application builds the SQLAlchemy URL itself and
   percent-encodes every component, so passwords containing `@ : / %` or
   spaces work without manual escaping.
2. **Full URL.** Set:

   ```dotenv
   DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/krikbuzz
   ```

   With this form you must percent-encode special characters in the password
   yourself: `@` → `%40`, `:` → `%3A`, `/` → `%2F`, `%` → `%25`.

The values must match Docker Compose: user `postgres`, database `krikbuzz`,
password equal to root `.env`'s `POSTGRES_PASSWORD`, and port equal to the
published host port (`POSTGRES_PORT` or the default 5432).

### Frontend `frontend/.env` (optional)

| Variable | Purpose | Default |
| --- | --- | --- |
| `VITE_API_BASE_URL` | Base URL used by the shared Axios instance | `http://localhost:8000/api` |

### Security rules applied

- `.env` files are excluded by `.gitignore`; only `*.env.example` templates are
  tracked.
- Settings objects redact their `repr`, and the application never logs
  `DATABASE_URL`, `DB_PASSWORD` or `POSTGRES_PASSWORD`.
- The compose file fails fast when `POSTGRES_PASSWORD` is unset rather than
  silently using a default credential.

---

## 7. Backend and Frontend Setup

Backend (PowerShell, from the repository root):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # then edit credentials as described above
```

If `Activate.ps1` is blocked, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` first, or invoke
`.venv\Scripts\python.exe` directly as shown in the verification section.

Frontend:

```powershell
cd frontend
npm install
```

---

## 8. Starting and Stopping PostgreSQL

Start only PostgreSQL (Redis can be started the same way):

```powershell
docker compose up -d postgres
```

Stop containers without touching data:

```powershell
docker compose stop postgres
```

Stop and remove the containers (the named volume keeps the data):

```powershell
docker compose down
```

Delete the data deliberately (destructive; only when you want a fresh
database):

```powershell
docker compose down -v
```

---

## 9. How FastAPI Connects to PostgreSQL (SQLAlchemy concepts)

- **Database engine** (`app/db/database.py`): one process-wide object that
  owns a pool of database connections. You never open sockets yourself; you ask
  the engine for a connection and it either reuses a pooled one or opens a new
  one. `pool_pre_ping` makes it drop connections that died during a PostgreSQL
  restart.
- **Session factory** (`SessionLocal` in `app/db/session.py`): a `sessionmaker`
  bound to the engine. It stamps out Session objects configured the same way
  every time, so no route invents its own settings.
- **Database session** (`Session`): a short-lived workspace that tracks the
  objects you load and the changes you want to save, and wraps them in
  transactions. Open it, do one unit of work, close it.
- **FastAPI dependency** (`get_db`): a generator dependency that yields one
  Session per request and closes it in a `finally` block, so a connection
  always returns to the pool even when the request raises an exception. In
  later phases routes will declare `db: Session = Depends(get_db)`.
- **The full path**: browser/Axios → HTTP request → FastAPI route → `get_db`
  hands the route a Session → the Session emits SQL through the engine's pool
  → psycopg 3 converts that SQL and parameters into the PostgreSQL wire
  protocol over TCP → PostgreSQL executes and returns rows → SQLAlchemy maps
  rows back to Python objects → FastAPI serialises the response as JSON.

At startup the application lifespan runs `SELECT 1` through the engine; if
PostgreSQL is unreachable the process logs a clear error, including a
traceback without credential values, and exits instead of serving while broken.
At shutdown the Redis client is closed and the engine pool is disposed.

---

## 10. Backend and Frontend Execution

Backend (from `backend/`, venv active):

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API docs: `http://localhost:8000/docs`. Health endpoint:
`http://localhost:8000/api/health` must return `{"status": "ok"}`.

Frontend (from `frontend/`):

```powershell
npm run dev
```

The home page at `http://localhost:5173` shows **Krikbuzz Live**, **Your
Real-Time Cricket Match Centre** and **System Status: Ready** once the backend
health check succeeds.

---

## 11. Verifying the Connection (PowerShell, step by step)

1. Start PostgreSQL:

   ```powershell
   docker compose up -d postgres
   ```

2. Check running containers:

   ```powershell
   docker ps
   ```

   `krikbuzz-postgres` must appear with status `(healthy)`.

3. Check PostgreSQL health in detail:

   ```powershell
   docker inspect krikbuzz-postgres
   ```

   In the JSON output, `State.Health.Status` must be `healthy`. A one-line
   equivalent:

   ```powershell
   docker inspect --format "{{.State.Health.Status}}" krikbuzz-postgres
   ```

4. Connect to PostgreSQL inside the container:

   ```powershell
   docker exec -it krikbuzz-postgres psql -U postgres -d krikbuzz
   ```

5. Verify the server version:

   ```sql
   SELECT version();
   ```

6. Verify the SQLAlchemy connection with `SELECT 1` (from `backend/`):

   ```powershell
   .\.venv\Scripts\python.exe -c "from sqlalchemy import text; from app.db.database import engine; print(engine.connect().execute(text('SELECT 1')).scalar_one())"
   ```

   Expected output: `1`

7. Verify FastAPI reaches PostgreSQL: start uvicorn (command above) and check
   that startup completes without the
   `PostgreSQL is not reachable at startup.` error, then:

   ```powershell
   Invoke-WebRequest -Uri http://127.0.0.1:8000/api/health -UseBasicParsing
   ```

8. Run the automated suite (from `backend/`):

   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

   Five tests must pass, including database and Redis connectivity. The
   connectivity tests skip with an explanatory message when the local
   containers are stopped, so the suite never depends on production services.

---

## 12. Connecting pgAdmin 4 (optional)

pgAdmin is a desktop UI for PostgreSQL. The application does not require it.

1. Install pgAdmin 4 (bundled with the Windows PostgreSQL installer or from
   pgadmin.org).
2. Make sure the container is running and healthy.
3. Open pgAdmin and set a master password when prompted.
4. Right-click **Servers → Register → Server**.
5. **General tab**:
   - Name: `Krikbuzz Local`
6. **Connection tab**:
   - Host name/address: `localhost`
   - Port: `5432` (or the `POSTGRES_PORT` override you configured)
   - Maintenance database: `krikbuzz`
   - Username: `postgres`
   - Password: the `POSTGRES_PASSWORD` value from the repository-root `.env`
   - Optionally tick *Save password*.
7. Click **Save**. The server tree should expand and show the `krikbuzz`
   database under **Databases**. Expanding it confirms end-to-end connectivity
   on exactly the same endpoint the FastAPI backend uses.

---

## 13. Common Connection Errors and Solutions

| Symptom | Cause | Solution |
| --- | --- | --- |
| `docker compose up` fails with `Set POSTGRES_PASSWORD in the repository root .env file` | Root `.env` missing or without a password | `Copy-Item .env.example .env`, then set `POSTGRES_PASSWORD`. |
| Backend exits with `PostgreSQL is not reachable at startup.` | Container stopped, wrong `DATABASE_URL`/`DB_*` values | Start the container, wait for `healthy`, and align user/password/port with root `.env` and `backend/.env`. |
| `psycopg.OperationalError: connection refused` | PostgreSQL still initialising or wrong port | Wait for the health check; confirm the published host port (`POSTGRES_PORT` override or default 5432). |
| `docker compose up` reports port 5432 or 6379 already in use | A native PostgreSQL/Redis or WSL relay occupies the port | Set `POSTGRES_PORT`/`REDIS_PORT` in the root `.env` (e.g. `55432`/`6390`) and use the same port in `backend/.env`. |
| `password authentication failed for user "postgres"` | Password mismatch between compose and backend settings | Put the identical password in root `.env` (`POSTGRES_PASSWORD`) and `backend/.env` (`DB_PASSWORD` or `DATABASE_URL`). |
| Container starts but old credentials still apply | The volume was initialised before you changed the user/password | Postgres only creates users on first volume initialisation; run `docker compose down -v`, then `docker compose up -d postgres` to reinitialise (this erases dev data). |
| Special characters in the password break `DATABASE_URL` | Unescaped `@ : / %` inside the URL | Prefer the `DB_*` parts form (the app encodes components), or percent-encode the password manually. |
| Docker commands fail with `failed to connect to the docker API` | Docker Desktop is not running | Start Docker Desktop and wait until the engine is ready. |
| Backend exits with `Redis is not reachable at startup.` | Redis container stopped | `docker compose up -d redis`, then restart uvicorn. |
| Frontend shows *Backend unreachable* | Backend not running or wrong `VITE_API_BASE_URL` | Start uvicorn and align `frontend/.env`. |

---

## 14. Project Directory Structure

```
krikbuzz-live/                  (repository root)
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py             FastAPI app factory + lifespan wiring
│   │   ├── core/
│   │   │   ├── config.py       Settings incl. database URL construction
│   │   │   └── logging.py      Logging configuration
│   │   ├── api/
│   │   │   └── health.py       GET /api/health router
│   │   ├── db/
│   │   │   ├── database.py     Engine, pooling, SELECT 1 probe
│   │   │   └── session.py      SessionLocal factory + get_db dependency
│   │   └── services/
│   │       └── redis_client.py Async Redis connection manager
│   ├── tests/
│   │   ├── test_health.py      Health endpoint + lifespan tests
│   │   └── test_connectivity.py PostgreSQL/Redis connectivity tests
│   ├── requirements.txt
│   ├── pytest.ini
│   ├── .env / .env.example
│   └── Dockerfile              Ready for later phases
├── frontend/
│   ├── src/                    Layout, Home page, Axios service, status hook
│   ├── index.html
│   ├── package.json
│   ├── .env.example
│   └── Dockerfile              Ready for later phases
├── docker-compose.yml          PostgreSQL 17 + Redis
├── .env / .env.example         Compose credentials and port overrides
├── .gitignore
└── README.md
```

| Directory | Responsibility |
| --- | --- |
| `backend/app/core` | Cross-cutting configuration: environment settings (including safe database URL construction) and logging. |
| `backend/app/api` | HTTP surface: routers only, no business rules or SQL. |
| `backend/app/db` | Engine, connection pooling, session factory and the request-scoped session dependency. |
| `backend/app/services` | Infrastructure services; currently the async Redis connection manager. |
| `backend/app/models`, `backend/app/schemas` | Not created yet; they arrive with the domain schema phase (empty packages would violate the project's no-empty-modules rule). |
| `backend/tests` | Automated tests: API behaviour and local-only infrastructure connectivity. |
| `frontend/src/components` | Reusable UI building blocks. |
| `frontend/src/pages` | Route-level screens. |
| `frontend/src/services` | Outbound HTTP through the shared Axios instance. |
| `frontend/src/hooks` | Reusable React hooks consuming the service layer. |

---

## Phase Boundary (important)

Implemented: application wiring, environment-based configuration, PostgreSQL
17 in Docker with persistent storage and health checks, SQLAlchemy 2.x
engine/session/dependency, startup `SELECT 1` verification, Redis connectivity,
health endpoint, frontend shell and home page, tests and documentation.

Explicitly **not** implemented: authentication, signup/login APIs, JWT, user or
match or ball database models, cricket simulation, scoreboard, WebSockets,
predictions, leaderboards, fan chat, AI commentary/moderation, "Ask Match",
application tables and migrations. Each belongs to a later phase.
