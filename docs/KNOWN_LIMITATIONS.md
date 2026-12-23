# Known Limitations & Deferred Decisions

1. **Fielding-side penalty runs not displayed separately in `InningsScoreboard`**:
   - Standalone penalty events awarded to the fielding team correctly do **not** inflate the batting team's innings total (`score`), preserving cricket scoring accuracy. However, the current `InningsScoreboard` schema (`extras.penalties`) models batting-side penalty credits only and has no separate fielding-team penalty field. Adding that field would require an approved API schema update.
2. **Frontend `sessionStorage` JWT storage**:
   - Access tokens are persisted in `sessionStorage` rather than `HttpOnly` cookies. While React escaping, bounded token TTLs, and Nginx CSP reduce XSS exposure, any future script injection in the origin could still read `sessionStorage`. Moving to cookie-based sessions with CSRF protection was deferred pending explicit architectural approval.
3. **Single-worker Uvicorn recommended for AI commentary**:
   - `CommentaryWorker` uses an in-process `asyncio.Queue`. Running `--workers 1` (as configured in `docker-compose.prod.yml`) avoids duplicate or uncoordinated background commentary workers; multi-process web scaling would later benefit from moving commentary generation to an external Redis stream/broker worker.
4. **Admin UI & team catalog UX scope**:
   - There is no `GET /api/admin/matches` or dedicated `/api/teams` endpoint; the admin dashboard reads matches from `GET /api/matches` (paginated) and collects participating integer `team_id` / `player_id` inputs according to existing schemas.
5. **External TLS & secret rotation are operator actions**:
   - `docker-compose.prod.yml` listens on port `80` behind an operator-managed TLS terminator (HTTPS/WSS). Any previously exposed local/development credentials should be rotated manually using the procedure in [AUTHENTICATION_AND_SECURITY.md](AUTHENTICATION_AND_SECURITY.md) prior to public deployment.
