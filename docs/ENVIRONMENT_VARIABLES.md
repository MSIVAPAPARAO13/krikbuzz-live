# Environment Variables Reference

All `.env` files are git-ignored (`.gitignore`). Use `.env.example`, `backend/.env.example`, and `frontend/.env.example` as templates. Never embed secrets in `VITE_*` variables (which are bundled into browser JavaScript).

## Root Compose (`.env`)

| Variable | Example / Default | Purpose |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | Strong random password | Superuser password for Postgres container. Must match `backend/.env`. |
| `POSTGRES_PORT` | `5432` (or custom local port) | Host port mapped to container `5432` in dev `docker-compose.yml`. |
| `REDIS_PORT` | `6379` (or custom local port) | Host port mapped to container `6379` in dev `docker-compose.yml`. |

## Backend (`backend/.env` / `backend/app/core/config.py`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_NAME` | `Krikbuzz Live` | Application title. |
| `ENVIRONMENT` | `development` | `development`, `test`, or `production` (controls HSTS/debug checks). |
| `DEBUG` | `true` | Enables Swagger/ReDoc docs (`/docs`, `/redoc`). Set `false` in production. |
| `LOG_LEVEL` | `INFO` | Stdout logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `DATABASE_URL` | — | Full SQLAlchemy psycopg3 URL (`postgresql+psycopg://...`). Overrides `DB_*` parts when set. |
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `localhost` / `5432` / `krikbuzz` / `postgres` | Structured DB connection parts (auto-escaped password). |
| `REDIS_URL` | `redis://localhost:6379/0` | Async Redis connection URL for Pub/Sub and rate limiters. |
| `JWT_SECRET_KEY` | **Required (32+ chars)** | HMAC-SHA256 signing secret for access tokens. Startup/auth fails if missing or `< 32` chars. |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Access token lifetime in minutes. |
| `AI_PROVIDER` | `gemini` | AI backend mode (`gemini` or `disabled`). |
| `GEMINI_API_KEY` | `""` | Server-side Google Gemini API key (never exposed to clients). |
| `AI_MODERATION_MODEL` | `gemini-2.5-flash-lite` | Model used for chat moderation. |
| `AI_COMMENTARY_MODEL` | `gemini-2.5-flash-lite` | Model used for ball-by-ball commentary. |
| `AI_ASK_MODEL` | `gemini-2.5-flash` | Model used for Ask Match synthesis. |
| `AI_TIMEOUT_SECONDS` | `5.0` | Timeout per Gemini HTTP call. |
| `AI_MAX_RETRIES` | `2` | Bounded retry count on transient Gemini errors. |
| `COMMENTARY_WORKER_CONCURRENCY` | `2` | Concurrent background tasks for AI commentary. |
| `COMMENTARY_QUEUE_SIZE` | `256` | Bounded commentary queue depth (`asyncio.Queue`). |
| `CHAT_RATE_LIMIT_MAX_MESSAGES` | `5` | Max approved/checked fan chat POSTs per window. |
| `CHAT_RATE_LIMIT_WINDOW_SECONDS` | `10` | Chat sliding window in seconds. |
| `ASK_RATE_LIMIT_MAX_REQUESTS` | `10` | Max Ask Match POSTs per window per user/IP. |
| `ASK_RATE_LIMIT_WINDOW_SECONDS` | `60` | Ask Match sliding window in seconds. |
| `TRUSTED_PROXY_IPS` | `[]` | JSON array of reverse proxy peer IPs allowed to supply `X-Forwarded-For` and `X-Forwarded-Proto`. |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | JSON array of explicit allowed browser origins (wildcard disallowed). |

## Frontend Build-Time (`frontend/.env`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `http://localhost:8000/api` | Public API base URL (set to `/api` behind Nginx in production builds). |
| `VITE_SITE_URL` | `""` | Optional canonical public site origin for SEO `<link rel="canonical">` and Open Graph tags. |
