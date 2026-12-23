# CI/CD & Release Process

## Continuous Integration (`.github/workflows/ci.yml`)

Every push to `main`/`master` and every pull request runs four automated jobs:

1. **`secret-hygiene`**: Verifies `.env`, `backend/.env`, and `frontend/.env` are never committed to Git.
2. **`backend-test`**: Starts PostgreSQL 17 and Redis 7 service containers, installs Python 3.12 dependencies, runs `alembic upgrade head && alembic check`, and executes the full `pytest -q` suite.
3. **`frontend-test-and-build`**: Installs Node 22 dependencies via `npm ci`, rejects any accidental Tailwind CSS dependency or config, runs `npm test` (Vitest), and verifies `npm run build` (`vite build`).
4. **`docker-validation`**: After tests pass, validates `docker compose -f docker-compose.prod.yml config -q` and builds production container images for `./backend` and `./frontend`.

No automated deployment to external cloud infrastructure runs without explicit human release sign-off.

## Release Checklist Workflow

1. Confirm all CI jobs are green on the target commit.
2. Confirm `alembic check` reports zero unmigrated model drift.
3. Take a pre-release `pg_dump -Fc` backup of the target database.
4. Pull/build release images and apply migrations (`alembic upgrade head`) if any exist.
5. Verify `/api/health`, public `/matches`, WebSocket `/ws`, and login/signup against staging before exposing production traffic.
