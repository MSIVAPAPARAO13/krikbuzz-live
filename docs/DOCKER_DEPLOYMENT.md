# Docker Deployment

Krikbuzz Live provides two distinct Docker Compose configurations:

- **`docker-compose.yml`** (local development infrastructure): Starts PostgreSQL 17 and Redis 7 bound to loopback (`127.0.0.1`) so the FastAPI backend and Vite frontend can run directly on the host with fast reload/debugging.
- **`docker-compose.prod.yml`** (provider-neutral production stack): Containerizes PostgreSQL 17, Redis 7, FastAPI backend (`backend/Dockerfile`), Nginx frontend (`frontend/Dockerfile` + `frontend/nginx.conf`), and an optional profile-gated `simulator` worker.

## Container Architecture (`docker-compose.prod.yml`)

- **Network isolation**: All services attach to an internal bridge network (`internal`). `postgres` and `redis` expose **no host ports** in production.
- **Persistent storage**: `postgres` stores database state in the named volume `krikbuzz_pg_data`.
- **Single-worker backend**: `backend` runs `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers`, preserving a single in-process `CommentaryWorker` queue without duplicate background tasks.
- **Frontend reverse proxy (`frontend/nginx.conf`)**:
  - Serves compiled Vite static assets from `/usr/share/nginx/html` (`VITE_API_BASE_URL=/api`).
  - Proxies `/api/*` and WebSocket `/ws` (`Upgrade` + `Connection "upgrade"`) to `http://backend:8000`.
  - Applies security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, CSP without `unsafe-eval`) and hides Nginx version (`server_tokens off`).
- **Optional Demo Simulator (`profiles: ["simulator"]`)**: Isolated container running `python -m app.services.simulator`, protected by PostgreSQL `pg_try_advisory_lock`. Never enabled by default inside web workers.

## Common Commands

```bash
# Validate rendered Compose configuration
docker compose -f docker-compose.prod.yml config -q

# Build backend & frontend images
docker compose -f docker-compose.prod.yml build

# Start core production services (PostgreSQL, Redis, backend, frontend)
docker compose -f docker-compose.prod.yml up -d

# Apply Alembic schema migrations (manual operator gate)
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head

# Provision an administrator interactively
docker compose -f docker-compose.prod.yml run --rm -it backend python create_admin.py --email admin@example.com --name "Match Admin"

# Optional: start the dedicated demo simulator profile
docker compose -f docker-compose.prod.yml --profile simulator up -d simulator
```
