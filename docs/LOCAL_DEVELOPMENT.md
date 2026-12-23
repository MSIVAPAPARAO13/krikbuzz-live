# Local Development Setup

## Prerequisites

- Docker Desktop (or Docker Engine + Compose) for PostgreSQL 17 and Redis 7
- Python 3.12+
- Node.js 20+ / 22+ and npm
- Google Chrome (only required to execute Playwright E2E browser tests)

## 1. Environment Configuration

Copy the tracked examples without committing real `.env` files:

```powershell
Copy-Item .env.example .env
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

Adjust root `.env` (`POSTGRES_PASSWORD`, and optional `POSTGRES_PORT` / `REDIS_PORT` if local ports conflict—this workspace uses `55432` and `6390` in Docker Compose override / local `.env`) and keep `backend/.env` synchronized:
- Set a 32+ character `JWT_SECRET_KEY`.
- Set `GEMINI_API_KEY` if testing live AI features (`AI_PROVIDER=disabled` works for offline/non-AI scoring flows).
- On Windows 11, prefer `127.0.0.1` instead of `localhost` in `DATABASE_URL` / `DB_HOST` and `REDIS_URL` to avoid IPv6 `::1` DNS fallback delays against IPv4 Docker port bindings.

## 2. Start PostgreSQL & Redis

```powershell
docker compose up -d
docker compose ps
```

## 3. Backend Setup & Migrations

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Apply database migrations and verify parity
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe check

# Inspect demo seed plan safely (dry run), then seed if empty
.\.venv\Scripts\python.exe seed_demo.py --dry-run
.\.venv\Scripts\python.exe seed_demo.py --confirm
```

Start the FastAPI backend (port `8000` by default, or `8001` if port `8000` is busy):

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

## 4. Bootstrap an Admin User (Optional, for Admin UI / Simulator API)

```powershell
cd backend
.\.venv\Scripts\python.exe create_admin.py --email admin@example.com --name "Match Admin"
```

## 5. Run the Dedicated Continuous Demo Simulator (Optional)

Run in a separate terminal (never imported into FastAPI startup):

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.services.simulator
```

## 6. Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Ensure `backend/.env` `CORS_ORIGINS` includes `http://localhost:5173` and `frontend/.env` `VITE_API_BASE_URL` matches your running backend (`http://127.0.0.1:8000/api` or `8001`).

## 7. Running Tests

- **Backend tests** (uses disposable test DBs, never touches dev `krikbuzz`):
  `cd backend && .\.venv\Scripts\python.exe -m pytest -q`
- **Frontend unit tests & production build**:
  `cd frontend && npm test && npm run build`
- **Playwright E2E tests** (requires backend + frontend running locally):
  `cd frontend && npm run test:e2e`
