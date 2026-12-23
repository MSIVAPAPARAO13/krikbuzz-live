# Real-Time Architecture & WebSockets

Krikbuzz Live broadcasts live match updates across one or more FastAPI backend processes using **Redis Pub/Sub**, **RealtimeHub**, and WebSockets (`/ws`).

## Event Delivery Pipeline

```
ScoringService / ChatService / PredictionService / CommentaryWorker
  │
  ▼ (1) Commit authoritative record to PostgreSQL
  │
  ▼ (2) Publish JSON event after commit to Redis channel:
        krikbuzz:match:{external_code}:balls
  │
  ▼ (3) Process-wide Redis subscriber (one shared listener per match channel)
  │
  ▼ (4) RealtimeHub (per-process bounded asyncio queues, max_queue=256)
  │
  ▼ (5) Connected WebSocket clients (slow consumers evicted safely)
```

## WebSocket Endpoint Contract

Connect using the match's public `external_code`:

```
GET /ws?matchId={external_code}&since={sequence}
```

- `matchId`: required public `external_code` (unknown/deleted matches close cleanly with code `4404`).
- `since`: non-negative integer (default `0`). On connect, the server subscribes to the live Redis hub *before* querying PostgreSQL (`seq > since`), replays missed ball events in ascending `sequence` order, and deduplicates live frames received during the replay boundary via a high-water sequence tracker.

## Event Types

1. **`ball`** (advances client replay `since` sequence):
   - Includes `"type": "ball"`, `"seq": <int>`, `"match_id": "<external_code>"`, `"event": "delivery" | "penalty"`, and the corresponding `"delivery"` or `"penalty"` payload matching `GET /api/matches/{external_code}/balls`.
2. **`ai_commentary`** (non-ball; does not alter replay `since`):
   - Triggered asynchronously after a committed delivery via `CommentaryWorker` (`match_id`, `sequence_no`, `text`, `created_at`).
3. **`prediction_settled`** & **`leaderboard_update`** (non-ball):
   - Emitted after an over completes and predictions settle (`10` exact / `3` adjacent / `0` miss), updating fan scores and live standings.
4. **`chat_message`** (non-ball):
   - Emitted after PostgreSQL commit of an AI-moderated fan message (`message_id`, `match_id`, `user`, `text`, `created_at`).

## Reconnection & Bounded Queue Protection

- **Frontend (`frontend/src/hooks/useMatchWebSocket.js`, `frontend/src/services/websocket/matchSocket.js`)**:
  - Connects once per match detail page and cleans up on unmount or match change.
  - Advances `lastSequenceRef` *only* on `ball` events (`seq`), reconnecting with exponential backoff (`since=<lastSequence>`).
  - Never treats Redis Pub/Sub as durable storage; reloads scoreboard cleanly and handles transient disconnects without blocking manual refresh.
- **Backend Slow-Consumer Eviction (`backend/app/services/realtime.py`)**:
  - Each client gets an explicit `asyncio.Queue(maxsize=256)`; stalled clients whose queues overflow are disconnected so one slow browser cannot stall Redis event delivery for other fans.
  - Periodic server heartbeats and Redis reconnect backoff keep connections healthy across transient Redis blips.
