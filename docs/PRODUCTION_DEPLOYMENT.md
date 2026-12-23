# Production Deployment Guide

This guide describes deploying Krikbuzz Live using a reverse proxy / load balancer with TLS termination in front of `docker-compose.prod.yml` (on a single VM/VPS or managed container host).

## 1. TLS Termination & Proxy Trust

`frontend/nginx.conf` listens on HTTP port `80` inside the container stack. In production:

1. Terminate TLS (`https://` and `wss://`) at an external reverse proxy or load balancer (Caddy, Nginx TLS, AWS ALB, Cloudflare Tunnel/Proxy, etc.).
2. Forward `Host`, `X-Real-IP`, `X-Forwarded-For`, and `X-Forwarded-Proto: https`.
3. Set `TRUSTED_PROXY_IPS` in the backend environment to the proxy IP(s) so:
   - Anonymous Ask Match rate limiting resolves real client IPs accurately without trusting spoofed headers from arbitrary clients.
   - FastAPI security middleware emits `Strict-Transport-Security: max-age=31536000; includeSubDomains` when `ENVIRONMENT=production` and the connection arrived over HTTPS.

## 2. Mandatory Pre-Launch Configuration

Before starting production containers:

1. Set strong, freshly generated secrets (never reuse dev values):
   - `POSTGRES_PASSWORD`
   - `JWT_SECRET_KEY` (32+ random URL-safe bytes)
   - `GEMINI_API_KEY` (only if live AI features are enabled; otherwise set `AI_PROVIDER=disabled`)
2. Set `ENVIRONMENT=production` and `DEBUG=false`.
3. Set `CORS_ORIGINS` strictly to your deployed HTTPS origin (for example `["https://krikbuzz.example.com"]`). Never use `["*"]`.
4. Set `VITE_SITE_URL=https://krikbuzz.example.com` and `VITE_API_BASE_URL=/api` when building the frontend image.

## 3. Initial Deployment Steps

1. Start `postgres` and `redis` and confirm healthchecks pass.
2. Run database migrations explicitly: `alembic upgrade head` followed by `alembic check`.
3. Verify schema revision is `k2_phase2_initial` with zero drift.
4. Bootstrap an initial admin account interactively using `create_admin.py` (never insert users via raw SQL).
5. Start `backend` and `frontend`, then verify `GET /api/health` returns `{"status": "ok"}`.
6. Smoke-test login, `/matches`, WebSocket `/ws`, predictions, chat rate limit/moderation, and Ask Match over `https://` / `wss://`.

## 4. Safe Rollback Strategy

- **Application-only rollback** (no schema change): Pin the previous container image digest and restart `backend`/`frontend`.
- **Never run `alembic downgrade` blindly in production**: `k2_phase2_initial` downgrade drops all tables and triggers. Always take a `pg_dump -Fc` snapshot before any release and restore from backup if database recovery is ever needed.
