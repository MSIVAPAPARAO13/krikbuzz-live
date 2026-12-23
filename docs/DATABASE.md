# Database Schema & Data Integrity

Krikbuzz Live runs on **PostgreSQL 17** using SQLAlchemy 2.x (`psycopg` 3 driver) and Alembic migrations.

Current schema revision: `k2_phase2_initial` (`backend/alembic/versions/k2_phase2_initial_schema.py`).

## Approved Tables (10 Tables)

| Table | Purpose | Key Constraints / Protections |
| --- | --- | --- |
| `users` | Registered fans and bootstrapped admins | Case-insensitive unique email index (`uq_users_email_lower`), `role` CHECK (`fan` \| `admin`), `is_active` boolean |
| `teams` | Cricket teams | Unique `name` and `short_name` |
| `players` | Player master records | Belongs to `teams` |
| `matches` | Cricket matches | Public `external_code`, `format` (`T10`\|`T20`\|`ODI`\|`TEST`), `status` (`scheduled`\|`live`\|`completed`\|`abandoned`), `ball_sequence_counter`, `deleted_at` soft-delete marker, deferred composite team FKs, immutability + soft-delete-only triggers |
| `match_teams` | Composite membership link `(match_id, team_id)` | Anchor for deferrable foreign keys ensuring `team_a`, `team_b`, `toss_winner`, and `winner` participate in the match |
| `match_players` | Match squad assignments | Unique `(match_id, player_id)`, roles, captain / wicket-keeper flags |
| `innings` | Match innings (`1..4`) | References `(match_id, batting_team_id)` and `(match_id, bowling_team_id)` via `match_teams`, `target_runs`, `status` |
| `balls` | Append-only ball & penalty event log | Monotonic `sequence_no` per match; stored generated columns (`is_legal`, `batter_faced`, `total_runs`, `dismissed`); exhaustive CHECK (`ck_balls_balls_event_state`) separating `is_delivery=true` deliveries from `is_delivery=false` standalone penalty events |
| `predictions` | Fan over-run predictions | One prediction per user/match/innings/over; numeric bucket `1..3` (`0-5`, `6-10`, `11+`); `status`, `points`, `actual_bucket` |
| `chat_messages` | Approved fan chat messages | Moderated before insert; supports soft visibility flags without hard deletion |

## Cricket Integrity Rules Enforced in PostgreSQL & Services

- **Overs Notation**: 6 legal balls = 1 completed over. `delivery_number_in_over` is an attempted-delivery ordinal (includes wides and no-balls) and must never be used to calculate overs. Legal balls exclude wides and no-balls (`is_legal` generated column); byes and leg-byes count as legal deliveries unless combined with a no-ball.
- **Dismissal Semantics**: Individual batter dismissal uses `player_out_id`, never `BOOL_OR(dismissed)` across deliveries (so non-striker run-outs do not mark the striker out). `retired_hurt` does not increment wickets or mark the batter out; `retired_out` does.
- **Penalties**: Standalone penalty events (`is_delivery = false`) allocate a `sequence_no`, carry `extras_penalty > 0` and `scoring_team_id`, consume zero legal balls, and do not assign batters/bowlers. Batting-team penalties contribute to innings runs and `extras.penalties`; fielding-team penalties do not inflate batting-team innings runs (currently not surfaced separately in `InningsScoreboard`).
- **Soft-Delete Policy**: Match-owned records are never hard-deleted, `ON DELETE CASCADE` is prohibited on match-owned records, and PostgreSQL triggers enforce soft-delete-only protection on `matches`.
