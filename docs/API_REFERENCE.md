# API Reference

Base prefix: `/api` (configurable via `API_PREFIX`, default `/api`).  
Public match routes identify matches by `external_code` (for example `demo`). Admin match, squad, and innings mutation routes take internal integer `match_id`.

## Health & Authentication

| Method | Path | Auth | Summary |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Returns `{"status": "ok"}`. |
| `POST` | `/api/auth/signup` | Public | Body `{"email", "password", "name"}`. Always creates `fan` role. Returns `201` with `{"token", "user": {"id", "email", "name", "role"}}`. |
| `POST` | `/api/auth/login` | Public | Body `{"email", "password"}`. Returns `200` with `{"token", "user"}` or uniform `401` on invalid/inactive credentials. |

## Public Matches, Scoring & Replay

| Method | Path | Auth | Summary |
| --- | --- | --- | --- |
| `GET` | `/api/matches` | Public | Query: `status` (`scheduled`\|`live`\|`completed`\|`abandoned`), `limit` (1–100, default 20), `offset` (>=0). Returns `{"matches": [...], "meta": {"page", "page_size", "total"}}`. |
| `GET` | `/api/matches/{external_code}/scoreboard` | Public | Returns `MatchScoreboard` (`{"match", "innings": [...]}`) with runs, wickets, legal balls, cricket `overs` (`"12.3"`), run rate, extras, batters, bowlers. |
| `GET` | `/api/matches/{external_code}/balls` | Public | Query: `since` (integer >=0, default 0). Returns `{"balls": [...]}` of `BallStreamEvent` objects (`event: "delivery" \| "penalty"`) strictly ordered by `sequence`. |
| `GET` | `/api/matches/{match_id}/innings` | Public | Lists innings for integer `match_id`. |
| `GET` | `/api/matches/{match_id}/innings/{innings_id}` | Public | Returns single innings details. |

## Predictions & Leaderboard

| Method | Path | Auth | Summary |
| --- | --- | --- | --- |
| `GET` | `/api/matches/{external_code}/predictions` | Fan (`403` for admin) | Returns the authenticated fan's predictions for that match (`{"predictions": [...]}`) ordered by `(innings, over)` so reloads immediately restore locked picks. |
| `POST` | `/api/matches/{external_code}/predictions` | Fan (`403` for admin) | Body `{"innings": 1..4, "over": >=1, "bucket": "0-5" \| "6-10" \| "11+"}`. Match-row lock coordinates against over start; rejects duplicates (`409`) or started/past overs (`422`). |
| `GET` | `/api/matches/{external_code}/leaderboard` | Public | Query: `limit` (1–100, default 20), `offset` (>=0). Returns ranked `entries` (`rank`, `user_id`, `display_name`, `points`, `exact_hits`, `adjacent_hits`, `total_predictions`) plus `meta`. |

## Fan Chat & Ask Match AI

| Method | Path | Auth | Summary |
| --- | --- | --- | --- |
| `GET` | `/api/matches/{external_code}/chat` | Public | Query: `limit` (1–100, default 50), `offset` (>=0). Returns `{"messages": [{"message_id", "match_id", "user", "text", "created_at"}], "meta": ...}`. |
| `POST` | `/api/matches/{external_code}/chat` | Fan (`403` for admin) | Body `{"text": "..."}` (1–500 chars). Enforces distributed Redis rate limit (`429` + `Retry-After`; fail-closed `503` if Redis down) and Gemini pre-persistence moderation (`422` if rejected, `503` if unavailable). Broadcasts via Redis Pub/Sub after commit. |
| `POST` | `/api/matches/{external_code}/ask` | Public or Bearer user | Body `{"question": "..."}` (1–500 chars). Enforces configurable Redis rate limit per authenticated `user:{id}` or client IP (`ip:{addr}`, `Retry-After` on `429`, fail-closed `503` if Redis down) before calling grounded DB queries + Gemini synthesis. Returns `{"answer": "..."}`. |

## Admin Operations

All admin endpoints require `role == "admin"` verified live against PostgreSQL (`get_current_admin`). Fans receive `403`.

| Method | Path | Summary |
| --- | --- | --- |
| `GET` | `/api/admin/teams` | List registered cricket teams (`teams`, `total`). |
| `POST` | `/api/admin/teams` | Create team (`name`, `short_name`). |
| `GET` | `/api/admin/players` | List registered players (optional `team_id` filter). |
| `POST` | `/api/admin/players` | Register player (`team_id`, `name`, optional `role`, styles). |
| `GET` | `/api/admin/matches` | List active matches including internal `match_id` for admin workflows. |
| `POST` | `/api/admin/matches` | Create match (`external_code`, `format`, `status`, `team_a_id`, `team_b_id`, `overs_limit`, optional `venue`, `start_at`). |
| `GET` | `/api/admin/matches/{match_id}` | Fetch active match details by integer `match_id`. |
| `PATCH` | `/api/admin/matches/{match_id}` | Partial update of permitted match fields (`format`, `status`, `venue`, `start_at`, `overs_limit`, `toss_winner_id`, `toss_decision`, `winner_id`, `result_summary`). |
| `POST` | `/api/admin/matches/{match_id}/squads` | Add player to match squad (`player_id`, optional `team_id`, `role_in_match`, `is_captain`, `is_wicket_keeper`). |
| `GET` | `/api/admin/matches/{match_id}/squads` | List match squad members. |
| `GET` | `/api/admin/matches/{match_id}/squads/{player_id}` | Fetch one squad member. |
| `PATCH` | `/api/admin/matches/{match_id}/squads/{player_id}` | Update squad role / captain / wicket-keeper flags. |
| `POST` | `/api/admin/matches/{match_id}/innings` | Create innings (`batting_team_id`, `bowling_team_id`, optional `target_runs`). |
| `POST` | `/api/matches/{external_code}/simulate` | Generate and persist one valid random delivery via `ScoringService`, returning `{"sequence", "over"}`. |

## WebSocket Endpoint

- `GET /ws?matchId={external_code}&since={seq}` — Subscribes to match updates (`ball`, `chat_message`, `ai_commentary`, `ai_innings_summary`, `prediction_settled`, `leaderboard_update`) and replays balls with `sequence > since` from PostgreSQL. See [REALTIME_WEBSOCKETS.md](REALTIME_WEBSOCKETS.md).
