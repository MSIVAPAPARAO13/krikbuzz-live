# Final Release Readiness Checklist

Use this checklist as the release gate before staging or production promotion.

## Application & Security Controls

- [x] `POST /api/matches/{external_code}/ask` enforces distributed Redis rate limiting before Gemini calls, respecting `TRUSTED_PROXY_IPS` and failing closed (`503`) on Redis outage.
- [x] `POST /api/matches/{external_code}/chat` enforces atomic Redis rate limiting and fail-closed Gemini moderation before PostgreSQL commit.
- [x] Secure out-of-band admin provisioning CLI (`backend/create_admin.py`) implemented with Argon2id hashing and refusal to promote existing accounts.
- [x] FastAPI security middleware sets `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and `Content-Security-Policy`; emits `Strict-Transport-Security` strictly in production over HTTPS.
- [x] `frontend/nginx.conf` configures SPA fallback, `/api/` and `/ws` proxy headers, `server_tokens off`, and strict React-compatible CSP.
- [x] Bootstrap 5 used exclusively on frontend; zero Tailwind CSS dependencies.
- [x] `.gitignore` excludes `.env`, `backend/.env`, `frontend/.env`, `.venv/`, `node_modules/`, and logs.

## Database & Migrations

- [x] Single Alembic head (`k2_phase2_initial`) with zero pending schema changes (`alembic check`).
- [x] Match-row `SELECT FOR UPDATE` locking protects delivery sequence allocation and prediction submission concurrency.
- [x] Simulator protected by PostgreSQL `pg_try_advisory_lock`.
- [x] Zero hard-delete endpoints or `ON DELETE CASCADE` on match-owned records.

## Pre-Production Operator Actions (Required Before Public Go-Live)

- [ ] Provision fresh production `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, and `GEMINI_API_KEY` (never reuse dev values).
- [ ] Configure TLS reverse proxy (`https://` / `wss://`) forwarding `X-Forwarded-Proto: https` and set `TRUSTED_PROXY_IPS` and explicit `CORS_ORIGINS`.
- [ ] Schedule automated off-host `pg_dump -Fc` backups and periodic disposable-DB restore drills.
- [ ] Configure centralized log collection and alerting on `5xx`, `503` fail-closed spikes, and container healthchecks.
