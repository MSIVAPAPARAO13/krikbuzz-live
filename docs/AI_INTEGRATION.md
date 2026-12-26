# AI Integration (Google Gemini)

Krikbuzz Live integrates Google Gemini (`backend/app/services/ai_provider.py`, `chat_service.py`, `commentary_service.py`, `ask_match_service.py`) across three bounded features. API keys stay strictly on the backend (`GEMINI_API_KEY`) and are never shipped to the browser.

## 1. Pre-Persistence Chat Moderation (`chat_service.py`)

- **Flow**: Fan `POST /api/matches/{code}/chat` passes Redis rate limiting first, then calls the moderation provider (`AI_MODERATION_MODEL`, default `gemini-2.5-flash-lite`) *before* inserting into `chat_messages`.
- **Fail-Closed Policy**:
  - Unsafe/abusive content raises `ChatModerationBlockedError` -> HTTP `422` (`"Message blocked by moderation policy."`).
  - Missing key, provider disabled, timeout (`AI_TIMEOUT_SECONDS`), or upstream outage raises `ServiceUnavailableError` -> HTTP `503` (messages are **never** silently approved when moderation is unavailable).

## 2. Asynchronous AI Ball-by-Ball Commentary (`commentary_service.py`)

- **Bounded Worker Pool**: Enqueued in-process (`COMMENTARY_WORKER_CONCURRENCY=2`, `COMMENTARY_QUEUE_SIZE=256`) strictly **after** `ScoringService` commits a delivery.
- **Zero Impact on Scoring**: Scoring requests never block waiting for Gemini latency; if Gemini fails or the queue reaches capacity, the committed delivery stands and the failure is logged without secrets.
- **Real-Time Broadcast & Persistence**: Generated commentary is broadcast live as an `ai_commentary` WebSocket event (`match_id`, `sequence_no`, `text`, `created_at`), persisted on `balls.commentary` (when null), and attached live in `MatchDetailPage`.
- **AI Innings Summary (3 Highlights)**: When an innings transitions to `completed` (all out, overs limit reached, or target chased), `ScoringService` enqueues an async `innings_summary` job on the same bounded `CommentaryWorker` queue after commit, publishing `ai_innings_summary` with 3 grounded highlights and scoreboard facts without blocking innings completion.
- **Multi-Worker Note**: Production deployments currently run Uvicorn with `--workers 1` so one in-process `CommentaryWorker` handles generation cleanly without duplicating background queues.

## 3. Grounded "Ask Match" Assistant (`ask_match_service.py`)

- **Endpoint**: `POST /api/matches/{external_code}/ask`
- **No LLM-Generated SQL**: User questions are routed to an allowlisted intent dispatcher (`classify_intent` + deterministic SQLAlchemy read queries in `AskMatchService`) supporting:
  - Current score / match summary (`get_match`, active innings scoreboard)
  - Top / leading run-scorers
  - Top wicket-takers & bowling economy
  - Boundaries / run rate / recent overs & deliveries
  - Fallback / unsupported out-of-domain questions rejected cleanly without hallucinating match facts.
- **Grounded Synthesis**: Verified PostgreSQL facts are supplied to `AI_ASK_MODEL` (`gemini-2.5-flash`) with a strict prompt instructing it not to invent facts outside provided match statistics. If `GEMINI_API_KEY` is unavailable, deterministic grounded text fallback still answers from verified database facts where supported, while distributed Redis rate limiting (`10 req / 60s` default) prevents abuse before any LLM request runs.
