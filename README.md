# Krikbuzz Live

**Krikbuzz Live** is a full-stack, real-time cricket match centre featuring live ball-by-ball scoring, WebSocket streaming with PostgreSQL-backed replay recovery, over-run predictions with live leaderboards, Redis rate-limited & Gemini AI-moderated fan chat, asynchronous AI commentary, grounded "Ask Match" Q&A, and a role-protected admin console.

---

## Technology Stack

- **Backend**: FastAPI, Python 3.12, SQLAlchemy 2.x (`psycopg` 3), Alembic (`k2_phase2_initial`), Argon2id passwords, HS256 JWT authentication, Google Gemini (`ai_provider.py`).
- **Database & Messaging**: PostgreSQL 17 (authoritative store with `SELECT FOR UPDATE` sequence allocation, advisory locks, stored generated cricket columns, and integrity triggers) + Redis 7 (Pub/Sub fanout and atomic Lua sliding-window rate limiting).
- **Frontend**: React 18, Vite, React Router v6, Bootstrap 5 (no Tailwind CSS), Axios, React Helmet Async, native WebSocket client (`MatchWebSocketClient`).
- **Deployment & CI**: `docker-compose.yml` (local infra), `docker-compose.prod.yml` (production stack with `frontend/nginx.conf`), `.github/workflows/ci.yml`.

---

## Features & Visual Proof Screenshots

### 1. Home Page & Live Match Discovery
Displays active live fixtures immediately, platform capabilities in a balanced 3×2 grid, and distinct scheduled/completed fixtures below (`/`).

![Home Page](docs/screenshots/01-home-page.png)

### 2. Match Directory & Multi-Criteria Filtering
Search matches by team name, short code, venue, or external code and filter by format (`T10`, `T20`, `ODI`, `TEST`) or status (`Live`, `Scheduled`, `Completed`, `Abandoned`) (`/matches`).

![Matches Directory](docs/screenshots/02-matches-directory.png)

### 3. Live Match Centre, Scoreboard, Batting/Bowling & Ball-by-Ball
Authoritative scoreboard backed by PostgreSQL cricket calculations (`is_legal` deliveries, cricket `1.4` over notation, extras breakdown, batting/bowling scorecards, and chronological ball-by-ball events) (`/matches/:matchCode`).

![Live Scoreboard and Ball-by-Ball](docs/screenshots/03-live-scoreboard-and-balls.png)

### 4. Completed Match Scoreboard & Result Summary
Supports finished matches with toss summary, multi-innings scorecards, and match result banners (`/matches/nks-vs-sts`).

![Completed Match View](docs/screenshots/05-completed-match.png)

### 5. Over Predictions, Leaderboard, Fan Chat, AI Commentary & Ask Match AI
- **Over Predictions & Leaderboard**: Fans predict upcoming over run buckets (`0-5`, `6-10`, `11+`) protected by `SELECT FOR UPDATE` match locking, with live legal-ball progress (`k/6 legal balls`), automatic reload hydration (`GET /api/matches/{external_code}/predictions`), and 409 conflict auto-sync; completed overs auto-settle (`10` exact / `3` adjacent / `0` miss) and broadcast leaderboard updates over WebSockets.
- **Real-Time Fan Chat**: Redis Lua rate-limited (`5 msg / 10s`) and fail-closed Gemini AI moderated before saving to PostgreSQL `chat_messages`.
- **AI Ball-by-Ball Commentary & Innings Summary**: Async `CommentaryWorker` generates delivery commentary via Gemini, persists to `balls.commentary`, attaches live `ai_commentary` frames inline to ball events, and publishes 3 grounded highlights via `ai_innings_summary` when an innings completes.
- **Ask Match AI Assistant**: Routes natural-language questions (including typo-tolerant matching like `"who is the highest runscroer in this amtch"`) strictly to allowlisted read-only PostgreSQL queries—never LLM-generated SQL—protected by per-user/IP Redis rate limiting (`10 req / 60s`).

![Predictions, Leaderboard, Fan Chat, AI Commentary, and Ask Match](docs/screenshots/04-predictions-chat-ask-ai.png)

### 6. Authentication & Role-Based Access Control
Clean login and fan signup experience (`/login`, `/signup`) enforcing email validation, minimum 8-character Argon2id passwords, and server-side DB role checks.

![Login Page](docs/screenshots/06-login-page.png)

### 7. Role-Protected Admin Console, Match/Squad Management & Live Simulation
Administrators manage matches, edit match metadata/toss/winners, configure 22-player squads (roles, captain, wicket-keeper), add innings, and trigger single-delivery simulation (`/admin`, `/admin/matches/:matchId`).

![Admin Console Overview](docs/screenshots/07-admin-dashboard.png)

![Admin Match and Squad Management](docs/screenshots/08-admin-match-squads.png)

---

## How to Log In & Credentials Guide

> **Important Email Domain Rule**: Pydantic `EmailStr` (`email-validator`) rejects special-use/reserved domains such as `.local`. Always use standard domains such as `@example.com` when creating accounts.

### Option A: Fan Account (Predictions & Live Chat)

Public signup always creates accounts with `role="fan"` (fans cannot access `/admin` routes, and admins cannot submit fan predictions or fan chat messages):

1. Open `/signup` (for example `http://localhost:5174/signup`).
2. Enter **Full name**, **Email address** (e.g. `fan1@example.com`), and a **Password** (minimum 8 characters, not whitespace-only).
3. You are automatically logged in and redirected to `/matches`.
4. To sign back in later, open `/login` and enter your email + password.

### Option B: Administrator Account (`/admin` & Simulate API)

Because `/api/auth/signup` intentionally forbids privilege escalation, administrators are created explicitly via the backend CLI [create_admin.py](backend/create_admin.py):

1. Run the interactive CLI from `backend/` (prompts for password privately so it never appears in command history):
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe create_admin.py --email admin@example.com --name "Match Admin"
   ```
   *(Replace `admin@example.com` if already provisioned; `create_admin.py` refuses duplicates and never promotes an existing fan account.)*
2. Open `/login` (e.g. `http://localhost:5174/login`).
3. Log in with the provisioned admin email and the password you entered at the prompt.
4. Click **Admin** in the top navigation bar (or visit `/admin`) to manage matches, squads, innings, and live simulation.

*(Local Dev Setup Note: If you created the sample local administrator during development setup, log in at `/login` using that provisioned `@example.com` email and password. Never hardcode or reuse development credentials in staging or production—always provision fresh credentials and rotate secrets before deploying.)*

---

## Complete API & WebSocket Endpoints Reference

Base HTTP prefix: `/api`. Public match routes use `external_code` (e.g. `demo`); admin match/squad/innings mutations use internal integer `match_id`.

### Health & Authentication

| Method | Endpoint | Auth | Request Body / Query | Response & Behavior |
| --- | --- | --- | --- | --- |
| `GET` | `/api/health` | Public | — | Executes DB readiness dependency and returns `200` `{"status": "ok"}`. |
| `POST` | `/api/auth/signup` | Public | `{"email", "password" (8–128), "name" (1–50)}` | Hashes password with Argon2id, creates `fan` user, returns `201` `{"token", "user": {"id", "email", "name", "role"}}`. Rejects duplicates with `409`. |
| `POST` | `/api/auth/login` | Public | `{"email", "password"}` | Verifies Argon2id password, returns `200` `{"token", "user"}` or uniform `401` on invalid/inactive accounts. |

### Public Match Discovery, Innings & Scoring Read APIs

| Method | Endpoint | Auth | Request Body / Query | Response & Behavior |
| --- | --- | --- | --- | --- |
| `GET` | `/api/matches` | Public | Query: `status` (`scheduled`\|`live`\|`completed`\|`abandoned`), `limit` (1–100, default `20`), `offset` (`>=0`) | Returns active (non-soft-deleted) matches `{"matches": [...], "meta": {"page", "page_size", "total"}}`. Public `id` is `external_code`. |
| `GET` | `/api/matches/{match_id}/innings` | Public | Path: integer `match_id` | Returns `{"innings": [...]}` with batting/bowling teams, target runs, and innings status. |
| `GET` | `/api/matches/{match_id}/innings/{innings_id}` | Public | Path: integer `match_id`, `innings_id` | Returns one `InningsPublic` record or `404`. |
| `GET` | `/api/matches/{external_code}/scoreboard` | Public | Path: `external_code` | Returns `MatchScoreboard` (`runs`, `wickets` excluding retired hurt, `legal_balls`, cricket `overs` e.g. `"1.4"`, `run_rate`, `extras`, `batters`, `bowlers`). |
| `GET` | `/api/matches/{external_code}/balls` | Public | Query: `since` (`>=0`, default `0`) | Returns `{"balls": [...]}` (`delivery` and standalone `penalty` events) ordered strictly by `sequence > since`, including `commentary`. |

### Over Predictions & Leaderboard

| Method | Endpoint | Auth | Request Body / Query | Response & Behavior |
| --- | --- | --- | --- | --- |
| `GET` | `/api/matches/{external_code}/predictions` | Fan JWT (`403` for admin) | — | Returns the authenticated fan's predictions `{"predictions": [...]}` ordered by `(innings, over)` so page reloads restore locked picks. |
| `POST` | `/api/matches/{external_code}/predictions` | Fan JWT (`403` for admin) | `{"innings": 1..4, "over": >=1, "bucket": "0-5" \| "6-10" \| "11+"}` | Locks parent match row (`SELECT FOR UPDATE`) to reject overs once ball 1 starts (`422`) and duplicates (`409`); stores `201` `PredictionPublic`. |
| `GET` | `/api/matches/{external_code}/leaderboard` | Public | Query: `limit` (1–100, default `20`), `offset` (`>=0`) | Returns ranked fans `{"entries": [{"rank", "user_id", "display_name", "points", "exact_hits", "adjacent_hits", "total_predictions"}], "meta"}`. |

### Fan Chat & Ask Match AI Assistant

| Method | Endpoint | Auth | Request Body / Query | Response & Behavior |
| --- | --- | --- | --- | --- |
| `GET` | `/api/matches/{external_code}/chat` | Public | Query: `limit` (1–100, default `50`), `offset` (`>=0`) | Returns paginated approved messages `{"messages": [{"message_id", "match_id", "user", "text", "created_at"}], "meta"}`. |
| `POST` | `/api/matches/{external_code}/chat` | Fan JWT (`403` for admin) | `{"text": "..."}` (1–500 chars) | Atomic Redis rate limit (`5/10s`, `429` + `Retry-After`) -> fail-closed Gemini moderation (`422` blocked, `503` unavailable) -> PostgreSQL commit -> Redis Pub/Sub broadcast. |
| `POST` | `/api/matches/{external_code}/ask` | Public or Bearer JWT | `{"question": "..."}` (1–500 chars) | Atomic Redis rate limit (`10/60s` per `user:{id}` or trusted `ip:{addr}`, `429` / fail-closed `503`) -> allowlisted DB queries + Gemini synthesis -> `{"answer": "..."}`. |

### Admin Match, Squad, Innings & Simulation APIs

All require `Authorization: Bearer <token>` whose user row in PostgreSQL has `role="admin"` (`403` for fans, `401` unauthenticated):

| Method | Endpoint | Request Body | Response & Behavior |
| --- | --- | --- | --- |
| `GET` | `/api/admin/teams` | Query: `limit`, `offset` | Returns registered teams (`teams`, `total`). |
| `POST` | `/api/admin/teams` | `{"name", "short_name"}` | Creates team (`201 TeamPublic`, `409` duplicate). |
| `GET` | `/api/admin/players` | Query: `team_id?`, `limit`, `offset` | Returns registered players (`players`, `total`). |
| `POST` | `/api/admin/players` | `{"team_id", "name", "role?", "batting_style?", "bowling_style?"}` | Registers player (`201 PlayerPublic`, `409` duplicate). |
| `GET` | `/api/admin/matches` | Query: `status?`, `limit`, `offset` | Lists active matches including internal `match_id` (`AdminMatchListResponse`). |
| `POST` | `/api/admin/matches` | `{"external_code", "format", "status", "team_a_id", "team_b_id", "overs_limit", "venue?", "start_at?"}` | Validates distinct teams, creates `matches` + `match_teams`, returns `201` `MatchPublic` (`409` on duplicate code). |
| `GET` | `/api/admin/matches/{match_id}` | Path: integer `match_id` | Returns `200` `MatchPublic` or `404` (soft-deleted matches excluded). |
| `PATCH` | `/api/admin/matches/{match_id}` | Partial `{"format?", "status?", "venue?", "start_at?", "overs_limit?", "toss_winner_id?", "toss_decision?", "winner_id?", "result_summary?"}` | Updates allowed fields (`extra="forbid"` rejects immutable IDs/teams); returns `200` `MatchPublic`. |
| `POST` | `/api/admin/matches/{match_id}/squads` | `{"player_id", "team_id?", "role_in_match?", "is_captain?", "is_wicket_keeper?"}` | Adds player to match squad (`201`, `409` duplicate, `422` leadership conflict). |
| `GET` | `/api/admin/matches/{match_id}/squads` | Path: integer `match_id` | Returns `{"squad": [...]}` for the match. |
| `GET` | `/api/admin/matches/{match_id}/squads/{player_id}` | Path: integer `match_id`, `player_id` | Returns single `SquadMemberPublic`. |
| `PATCH` | `/api/admin/matches/{match_id}/squads/{player_id}` | Partial `{"role_in_match?", "is_captain?", "is_wicket_keeper?"}` | Updates squad attributes (`200`). |
| `POST` | `/api/admin/matches/{match_id}/innings` | `{"batting_team_id", "bowling_team_id", "target_runs?"}` | Creates match innings (`201`, validates participating teams). |
| `POST` | `/api/matches/{external_code}/simulate` | Empty body | Generates and commits one valid random delivery via `ScoringService` (updates scoreboard, settles completed overs, enqueues AI commentary), returning `201` `{"sequence", "over"}`. |

### Real-Time WebSocket Stream

| Protocol | Endpoint | Behavior & Event Types |
| --- | --- | --- |
| `WS` | `/ws?matchId={external_code}&since={seq}` | Subscribes to Redis channel `krikbuzz:match:{external_code}:balls` with single-serialize fan-out (`_PreparedPayload`), replays committed PostgreSQL balls with `sequence > since`, and streams deduplicated `ball`, `ai_commentary`, `ai_innings_summary`, `prediction_settled`, `leaderboard_update`, and `chat_message` events. Closes `4404` / `1008` if match not found. |

---

## Quick Start (Local Development)

1. **Copy environment templates** (never commit real `.env` files):
   ```powershell
   Copy-Item .env.example .env
   Copy-Item backend\.env.example backend\.env
   Copy-Item frontend\.env.example frontend\.env
   ```
2. **Start PostgreSQL 17 & Redis 7**:
   ```powershell
   docker compose up -d
   ```
3. **Initialize backend, verify migrations, and seed demo match**:
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\alembic.exe check
   .\.venv\Scripts\python.exe seed_demo.py --dry-run
   .\.venv\Scripts\python.exe seed_demo.py --confirm
   ```
4. **Provision an admin user**:
   ```powershell
   .\.venv\Scripts\python.exe create_admin.py --email admin@example.com --name "Match Admin"
   ```
5. **Run backend, optional simulator, and frontend**:
   ```powershell
   # Terminal 1: FastAPI backend (use 8001 if 8000 is occupied)
   cd backend
   .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000

   # Terminal 2 (optional): Continuous demo match simulator (pg_try_advisory_lock protected)
   cd backend
   .\.venv\Scripts\python.exe -m app.services.simulator

   # Terminal 3: React frontend (use --port 5174 if 5173 is occupied)
   cd frontend
   npm install
   npm run dev
   ```

See [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md) for Windows loopback (`127.0.0.1` vs `localhost`) and custom port notes.

---

## Documentation Index

| Document | Contents |
| --- | --- |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Layered system architecture, real-time flow, and 100,000-fan scaling analysis |
| [DATABASE.md](docs/DATABASE.md) | PostgreSQL 17 schema, 10 tables, cricket constraints, and soft-delete rules |
| [API_REFERENCE.md](docs/API_REFERENCE.md) | Detailed REST & WebSocket endpoint reference |
| [AUTHENTICATION_AND_SECURITY.md](docs/AUTHENTICATION_AND_SECURITY.md) | Argon2id, JWT, RBAC, `create_admin.py`, rate limiting, headers, `sessionStorage` trade-off, secret rotation |
| [REALTIME_WEBSOCKETS.md](docs/REALTIME_WEBSOCKETS.md) | Redis Pub/Sub pipeline, `/ws` replay protocol, slow-consumer protection |
| [AI_INTEGRATION.md](docs/AI_INTEGRATION.md) | Gemini moderation, async commentary worker, and grounded Ask Match |
| [LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md) | Local setup, seeding, simulator worker, and test commands |
| [ENVIRONMENT_VARIABLES.md](docs/ENVIRONMENT_VARIABLES.md) | All backend, compose, and Vite environment variables |
| [DOCKER_DEPLOYMENT.md](docs/DOCKER_DEPLOYMENT.md) | Production Docker Compose, Nginx proxy, and simulator profile |
| [PRODUCTION_DEPLOYMENT.md](docs/PRODUCTION_DEPLOYMENT.md) | TLS termination, proxy trust, pre-launch checklist, rollback rules |
| [BACKUP_AND_RESTORE.md](docs/BACKUP_AND_RESTORE.md) | `pg_dump` / `pg_restore` backup and disposable verification runbook |
| [MONITORING_AND_LOGGING.md](docs/MONITORING_AND_LOGGING.md) | Logging conventions, secret redaction, health endpoints, alert signals |
| [CI_CD_AND_RELEASE.md](docs/CI_CD_AND_RELEASE.md) | GitHub Actions CI gates and manual release verification |
| [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Diagnosing port conflicts, Windows `::1` latency, fail-closed `503`s, CORS |
| [KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md) | Explicit documented constraints |
| [FINAL_RELEASE_CHECKLIST.md](docs/FINAL_RELEASE_CHECKLIST.md) | Pre-production release readiness checklist |
