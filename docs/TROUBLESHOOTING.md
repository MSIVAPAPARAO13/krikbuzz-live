# Troubleshooting Guide

## Common Issues & Fixes

### 1. Slow local requests (~2 seconds) on Windows 11
- **Cause**: Using `localhost` in `DATABASE_URL` / `DB_HOST` or `REDIS_URL` triggers IPv6 `::1` SYN timeout fallback when Docker Desktop only binds IPv4 `127.0.0.1`.
- **Fix**: Set `DB_HOST=127.0.0.1` and `REDIS_URL=redis://127.0.0.1:PORT/0` in `backend/.env`.

### 2. Port 8000, 5432, or 6379 already in use locally
- **Cause**: Another native service or stale process holds the default port.
- **Fix**: Check listeners (`netstat -ano | findstr :8000`), set `POSTGRES_PORT` / `REDIS_PORT` in root `.env`, update `backend/.env` to match, and bind Uvicorn to an alternate port such as `8001` (updating `VITE_API_BASE_URL` in `frontend/.env` accordingly).

### 3. `POST /api/matches/{code}/chat` or `/ask` returns HTTP `503`
- **Cause**: Both endpoints fail closed when Redis is unreachable (distributed rate limiters cannot operate silently open), or when Gemini moderation fails/is unconfigured for `/chat`.
- **Fix**: Verify `docker compose ps` (`krikbuzz-redis` healthy), confirm `REDIS_URL` matches Redis's mapped port, and verify `AI_PROVIDER=gemini` with a valid `GEMINI_API_KEY` for chat moderation.

### 4. Second simulator exits immediately
- **Cause**: Expected duplicate-worker protection! Only one simulator worker can hold the PostgreSQL advisory lock (`pg_try_advisory_lock`) per match code at a time.
- **Fix**: Stop the existing simulator worker cleanly (`Ctrl-C` / container stop) before starting a replacement.

### 5. CORS errors in browser dev console
- **Cause**: `CORS_ORIGINS` in `backend/.env` does not match the frontend origin (e.g., `http://localhost:5173` vs `http://127.0.0.1:5173`).
- **Fix**: Ensure the exact browser origin appears in `CORS_ORIGINS` (`["http://localhost:5173"]`).

### 6. Admin routes return `403` for a newly signed-up user
- **Cause**: Public `/api/auth/signup` strictly creates `fan` users.
- **Fix**: Provision an admin explicitly with `backend/create_admin.py` using a new email address.
