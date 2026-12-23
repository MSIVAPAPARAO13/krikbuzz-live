# Authentication, Authorization & Security Controls

## Password Hashing & JWTs

- **Password Hashing (`backend/app/core/security.py`)**: Uses `Argon2id` via `argon2-cffi` (`PasswordHasher`). Passwords are never trimmed, lowercased, or truncated prior to verification, and hashes are never serialized in API responses or logs.
- **JWT Signing (`backend/app/core/jwt.py`)**: Issues HS256 bearer tokens with `sub`, `exp`, `iat`, `iss`, and `aud`. Token creation and verification explicitly restrict allowed algorithms to `["HS256"]`, reject empty/short (`< 32` chars) secrets, validate issuer/audience/expiration, and verify against PostgreSQL on every protected request.
- **Server-Side RBAC (`backend/app/api/deps.py`)**:
  - `get_current_user`: loads the `User` from PostgreSQL by JWT `sub` and requires `is_active=True`.
  - `get_current_fan`: requires `user.role == "fan"` (admins are rejected with `403`).
  - `get_current_admin`: requires `user.role == "admin"` (fans are rejected with `403`).

## Admin Bootstrapping CLI (`backend/create_admin.py`)

Public signup (`/api/auth/signup`) always creates `fan` accounts. Administrators must be bootstrapped explicitly out-of-band using the CLI:

```powershell
# Interactive hidden password prompt (recommended; password never enters shell history)
.\.venv\Scripts\python.exe create_admin.py --email admin@example.com --name "Match Admin"
```

Safety rules enforced by `create_admin.py` and `AuthService.provision_admin`:
- Normalizes email identically to signup/login (`strip().lower()`).
- Hashes passwords with Argon2id; rejects short (`< 8` chars) or whitespace-only passwords.
- Runs inside a database transaction.
- **Refuses existing emails** (both admins and fans) and exits non-zero—never silently promotes an existing fan account.

## Rate Limiting & Fail-Closed Protections

- **Fan Chat (`POST /api/matches/{code}/chat`)**: Atomic Redis Lua sliding-window limiter (`CHAT_RATE_LIMIT_MAX_MESSAGES` / `CHAT_RATE_LIMIT_WINDOW_SECONDS`, default 5 requests / 10 seconds per fan `user_id`). Returns `429` with `Retry-After` when exceeded and fails closed with `503` if Redis is unreachable.
- **Ask Match AI (`POST /api/matches/{code}/ask`)**: Atomic Redis Lua sliding-window limiter (`ASK_RATE_LIMIT_MAX_REQUESTS` / `ASK_RATE_LIMIT_WINDOW_SECONDS`, default 10 requests / 60 seconds). Authenticated callers are keyed by `user:{id}`; anonymous callers are keyed by `ip:{client_ip}`. `X-Forwarded-For` is trusted **only** when the peer TCP IP is in `TRUSTED_PROXY_IPS`; otherwise `request.client.host` is used directly. Fails closed with `503` if Redis is unreachable.

## HTTP Security Headers & CORS

- **FastAPI Middleware (`backend/app/main.py`)**: Attaches `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, and `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` on API responses.
- **HSTS**: `Strict-Transport-Security: max-age=31536000; includeSubDomains` is emitted **only** when `ENVIRONMENT=production` AND the request arrived over HTTPS (either direct `https` scheme or `X-Forwarded-Proto: https` from a peer listed in `TRUSTED_PROXY_IPS`).
- **Nginx (`frontend/nginx.conf`)**: Sets `server_tokens off`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and a React/Bootstrap-compatible CSP without `unsafe-eval`.
- **CORS (`backend/app/core/config.py`)**: Explicit origin list via `CORS_ORIGINS`; rejects wildcard `*` combinations when credentials are enabled.

## Frontend Token Storage Trade-Off (`sessionStorage`)

The React frontend currently stores the JWT bearer token and non-sensitive user metadata in browser **`sessionStorage`** (`frontend/src/context/AuthContext.jsx`).

- **Benefits**: Scoped per browser tab/session (cleared when the tab closes, reducing persistent cross-session theft compared to `localStorage`), works cleanly across separate API/frontend development ports without cookie SameSite/CSRF token endpoints, and requires no API contract changes.
- **XSS Risk Trade-Off**: Any stored token readable by JavaScript in `sessionStorage` could be exfiltrated if an Cross-Site Scripting (XSS) vulnerability occurred in the frontend.
- **Mitigations Applied**: React auto-escapes JSX text nodes (never using `dangerouslySetInnerHTML` for chat, match commentary, or AI answers), Nginx applies a strict CSP blocking inline/eval scripts, and backend token lifetimes remain bounded (`JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30`). Migrating to `HttpOnly; Secure; SameSite=Lax` cookies plus CSRF protection would eliminate JS token readability, and remains a documented future architectural option requiring explicit API approval.

## Secret Rotation Procedure (Post-Incident / Compromised Dev Password)

Never store real secrets in Git, CI logs, or documentation. To rotate the PostgreSQL password cleanly without losing volume data:

1. Generate a strong new password offline (do not print it to shared logs).
2. Update the Postgres role password inside the running Postgres instance:
   `docker exec -it krikbuzz-postgres psql -U postgres -c "\password postgres"`
3. Update `POSTGRES_PASSWORD` in root `.env` and `DATABASE_URL` / `DB_PASSWORD` in `backend/.env`.
4. Restart the backend process / containers so pools reconnect with the new password.
5. Verify health (`GET /api/health`) and `alembic check` without exposing credentials in terminal output.
6. Separately rotate `JWT_SECRET_KEY` (invalidates existing bearer tokens) and `GEMINI_API_KEY` if ever suspected exposed.
