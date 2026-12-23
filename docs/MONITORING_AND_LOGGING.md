# Monitoring & Logging

## Logging Architecture (`backend/app/core/logging.py`)

- **Stdout-only logs**: `configure_logging(settings)` writes structured text logs to `stdout` at `LOG_LEVEL` (`INFO` default) suitable for Docker container log drivers and cloud aggregators.
- **Noisy access suppression**: `uvicorn.access` is dialed to `WARNING` by default to reduce log volume while retaining application warnings and errors.
- **Secret redaction**:
  - Passwords, Argon2id hashes, JWT bearer tokens, `JWT_SECRET_KEY`, `GEMINI_API_KEY`, and `DATABASE_URL` credentials are never intentionally logged.
  - Database config logs use sanitized/redacted error messages; Gemini exceptions are caught cleanly in `ai_provider.py` without dumping headers or API keys.

## Health & Readiness Signals

| Check | Endpoint / Command | Expected Result |
| --- | --- | --- |
| Backend HTTP & DB readiness | `GET /api/health` | HTTP `200`, `{"status": "ok"}` (also verifies DB connectivity via `get_db`) |
| PostgreSQL container | `pg_isready -U postgres -d krikbuzz` | Exit `0` |
| Redis container | `redis-cli ping` | `PONG` |
| Frontend container | `wget -qO- http://127.0.0.1/index.html` | HTTP `200` |

## Key Operational Metrics to Alert On

1. **HTTP 5xx rate & `/api/health` failures**: Indicates Postgres loss, app startup failure, or unhandled exception.
2. **HTTP `503` spikes on `/chat` or `/ask`**: Indicates Redis unavailability (fail-closed rate limiter) or Gemini moderation unavailability (fail-closed moderation).
3. **HTTP `429` spikes on `/chat` or `/ask`**: May indicate spam/bot traffic hitting sliding-window rate limits.
4. **WebSocket disconnects / queue-full evictions**: Inspect logs from `RealtimeHub` and `RedisMatchSubscriber` for slow consumers or Redis reconnection loops.
5. **Commentary queue saturation**: Log warnings from `CommentaryWorker` when `COMMENTARY_QUEUE_SIZE` (default `256`) drops overflow tasks.
6. **PostgreSQL connection exhaustion & advisory lock contention**: Monitor active connections (`pg_stat_activity`) and simulator lock acquisition logs.
