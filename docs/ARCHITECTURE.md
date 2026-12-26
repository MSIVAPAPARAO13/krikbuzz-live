# System Architecture

Krikbuzz Live is a real-time cricket match centre built with a layered FastAPI backend, PostgreSQL 17 as the authoritative persistence store, Redis 7 for distributed Pub/Sub and atomic sliding-window rate limiting, Google Gemini for optional AI workflows, and a React 18 + Vite + Bootstrap 5 single-page frontend.

## High-Level Component Diagram

```
                        HTTPS / WSS (TLS termination)
                                      │
                        ┌─────────────▼─────────────┐
                        │  Nginx Reverse Proxy      │
                        │  frontend/nginx.conf      │
                        └──┬─────────────────────┬──┘
             Static SPA /  │                     │ /api/* and /ws
           HTML + assets   │                     │
                           ▼                     ▼
                ┌──────────────────┐   ┌───────────────────────┐
                │ React 18 + Vite  │   │ FastAPI + Uvicorn     │
                │ Bootstrap 5 UI   │   │ (backend/app/main.py) │
                └──────────────────┘   └──┬────────┬────────┬──┘
                                          │        │        │
                       SQLAlchemy 2.x     │        │        │ Gemini REST / SDK
                    (SELECT FOR UPDATE)   │        │        │ (timeout & retry bounded)
                                          ▼        │        ▼
                                ┌─────────────┐    │   ┌──────────────────┐
                                │ PostgreSQL  │    │   │ Google Gemini    │
                                │     17      │    │   │ Moderation / AI  │
                                └─────────────┘    │   └──────────────────┘
                                                   │
                                      Redis Pub/Sub & Lua
                                                   ▼
                                         ┌──────────────────┐
                                         │     Redis 7      │
                                         └──────────────────┘

Dedicated Worker (optional profile, never started inside FastAPI lifespan):
  python -m app.services.simulator ──► pg_try_advisory_lock ──► ScoringService ──► DB + Redis
```

## Backend Layering

The backend (`backend/app/`) enforces strict separation of concerns:

- **API Routers (`backend/app/api/`)**: HTTP and WebSocket transport only. Validates inputs with Pydantic schemas, enforces auth/role dependencies (`deps.py`), maps domain exceptions to HTTP status codes, and formats public responses without exposing internal secrets or database IDs unnecessarily.
- **Services (`backend/app/services/`)**: Business logic, transaction boundaries, row locking (`SELECT FOR UPDATE`), Redis Pub/Sub orchestration, prediction settlement, rate limiting, and AI integration.
- **Repositories (`backend/app/repositories/`)**: Encapsulated SQLAlchemy 2.x queries without business decisions.
- **Models & Schemas (`backend/app/models/`, `backend/app/schemas/`)**: Ten PostgreSQL tables managed via Alembic (`k2_phase2_initial`) and strict Pydantic v2 DTOs (`extra="forbid"` on mutating payloads).

## Source-of-Truth & Real-Time Guarantees

- **PostgreSQL is the single source of truth** for matches, innings, deliveries, penalty events, over predictions, leaderboard points, and approved chat messages.
- **Sequence allocation** for match balls uses `SELECT ... FOR UPDATE` on the parent `matches` row so concurrent scorers/simulators receive strictly monotonic `sequence_no` values and roll back sequence counters cleanly if an insert fails.
- **Redis Pub/Sub is ephemeral transport**: balls and chat messages commit in PostgreSQL *before* publishing to Redis (`krikbuzz:match:{external_code}:balls`). If Redis publishing fails, the committed database record is preserved and clients recover missed events from PostgreSQL via `/ws?matchId={code}&since={seq}` replay and `GET /api/matches/{code}/balls?since={seq}`.
- **Dedicated Simulator Worker**: `app.services.simulator` runs as an isolated worker protected by PostgreSQL session-level `pg_try_advisory_lock` keyed deterministically per match (`advisory_lock_key(match_code)`).

## Frontend Architecture

The frontend (`frontend/src/`) uses React 18, React Router v6, Bootstrap 5 (no Tailwind CSS), Axios (`services/api.js`), React Context (`AuthContext.jsx`), and a bounded WebSocket hook (`useMatchWebSocket.js`) tracking `lastSequenceRef` per match for deduplicated reconnect replay.

---

## 100,000-Fan Scaling Analysis ("What Breaks First at 100,000 Concurrent Fans?")

> **Note:** Automated testing verified **50 simultaneous WebSocket connections** against a live Uvicorn + Redis + PostgreSQL instance in `backend/tests/test_batch3_realtime.py`. The capacity engineering analysis below evaluates architectural limits at **100,000 concurrent fans** analytically rather than claiming an executed 100k-connection load test.

### What Breaks First (Ranked by Likely Failure Order)

1. **OS File Descriptors & Single Uvicorn Process Socket Limit (~1k–10k connections):**
   - A single-process Uvicorn instance (`docker-compose.prod.yml` currently uses `--workers 1` with no horizontal replicas) shares one Python event loop, one `RealtimeHub`, and one OS `ulimit -n` socket table.
   - Reaching 100,000 open WebSocket connections on one container hits kernel ephemeral/socket FD limits (`EMFILE`), memory pressure (~20–40 KB per idle socket + TLS + asyncio task + `asyncio.Queue(maxsize=256)` = ~2–4 GB+ just for buffers), and event-loop scheduling jitter long before 100k.
2. **Thundering Herd Scoreboard Poll on Every Delivery (`GET /api/matches/{code}/scoreboard`):**
   - While WebSocket ball fan-out is pre-serialized once per delivery (`_PreparedPayload` / `send_text`), clients that call REST `/scoreboard` on delivery receipt amplify 100k fans into 100k HTTP reads per delivery unless cached or debounced.
   - **Mitigation already present:** `MatchDetailPage.jsx` coalesces scoreboard sync (`scoreboardSyncRef`) instead of parallel fetches; **next scaling step:** cache `MatchScoreboard` in Redis for ~1–2s (or invalidate on commit sequence) and read from PostgreSQL read replicas, OR push compact delta summaries in WebSocket events.
3. **PostgreSQL Connection Exhaustion During Reconnect Storms:**
   - If a reverse proxy or network blip drops 100,000 WebSockets at once, reconnect replay (`/ws?matchId=...&since=...`) triggers concurrent `get_replay_snapshot` queries against SQLAlchemy's default QueuePool (`pool_size` + `max_overflow` << 100k), saturating `max_connections` (PostgreSQL default 100).
   - **Mitigation already present:** Frontend `MatchWebSocketClient` applies jittered exponential backoff (`base=500ms`, `max=15s`, random `0..150ms` jitter) and closes/cleans timers cleanly.
   - **Production scaling next steps:** Place **PgBouncer** (transaction pooling) in front of PostgreSQL, add Redis-cached recent ball windows (`ZSET`/`LIST` keyed by `(match_code, seq)`) to serve reconnects without hitting PostgreSQL when only recent sequences are missed, and route HTTP read traffic (`GET /balls`, `GET /scoreboard`, `GET /leaderboard`) to read replicas.
4. **Redis Pub/Sub & Fan-Out Serialization Cost:**
   - Redis Pub/Sub pushes 1 copy of each event *per subscribed backend worker* (not 100k copies), so Redis itself handles 20–50 backend workers easily.
   - Inside each backend node, pre-serializing the JSON payload once in `RealtimeHub._broadcast_local` and transmitting `websocket.send_text(raw_json)` eliminates `O(N)` `json.dumps()` CPU cost (`1` serialize instead of `N`).
   - **Backpressure already present:** Bounded `ClientHandle.queue(maxsize=256)` + `SEND_TIMEOUT_SECONDS = 2.0` drops slow/stalled clients instead of letting memory grow unboundedly.
5. **Gemini API Quotas & External Latency During Chat/Ask Spikes:**
   - Synchronous moderation on high fan-chat volume and public Ask Match calls hit upstream Gemini RPM/TPM limits first.
   - **Mitigations already present:** Atomic Redis Lua rate limiters (`5 req / 10s` per user for chat, configurable `ASK_RATE_LIMIT_MAX_REQUESTS` for Ask Match), strict `AI_TIMEOUT_SECONDS`, bounded retries (`AI_MAX_RETRIES`), and Redis `CommentaryWorker` bounded queue (`COMMENTARY_QUEUE_SIZE=256`).

### Horizontal Scaling & Capacity Blueprint for 100,000 Fans

| Layer | Target Sizing / Design for 100k Concurrent Fans |
|---|---|
| **Edge / Load Balancing** | L4/L7 load balancer (ALB / Cloudflare / Nginx) with WebSocket upgrade timeouts >= 90s (`proxy_read_timeout`), TLS termination at edge, and least-connections routing (no sticky session state required by `/ws` because Redis Pub/Sub syncs across all API pods). |
| **Backend Fan-Out Fleet** | 20–25 stateless FastAPI/Uvicorn pods (`4–5k` concurrent sockets each; ~2–3 GB total cluster RAM for WS tasks), raising container `ulimit -n` >= 65536 and tuning `somaxconn` / TCP keepalives. |
| **Redis Tier** | Dedicated Redis 7 cluster/managed Upstash primary + read/PubSub separation: one Redis Pub/Sub fan-out stream to ~25 backend pods requires only ~25 Pub/Sub writes per ball (`25 * 1 KB` = 25 KB/ball). |
| **PostgreSQL Tier** | PostgreSQL 17 Primary behind **PgBouncer** for transactional writes (`matches` row lock `SELECT FOR UPDATE`, `balls`, `predictions`, `chat_messages`), plus 1–2 streaming read replicas for scoreboard/history/leaderboard bursts; Redis short-TTL cache on `GET /scoreboard` & `GET /balls`. |
| **Async Workers** | Separate `CommentaryWorker` and `simulator` from HTTP/WS auto-scaled web pods (`--workers 1` dedicated worker deployment or distributed Redis consumer group `XREADGROUP`) so scoring commentary jobs never duplicate across web replicas. |
| **Observability & Autoscaling** | Track active WS gauge (`hub.connection_count()`), slow-consumer eviction rate, p50/p95/p99 broadcast latency, Redis ping RTT, PostgreSQL pool checkout wait time, and autoscale web pods at 65% CPU or 4,000 active sockets/pod with staggered graceful drain (`SIGTERM` + reconnect jitter). |
