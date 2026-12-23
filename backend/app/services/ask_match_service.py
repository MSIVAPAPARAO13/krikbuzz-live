"""Ask Match AI Assistant using strict allowlisted read-only DB queries.

Security guarantees:
- The LLM NEVER generates, receives, or executes SQL.
- Only predefined, allowlisted query functions backed by existing SQLAlchemy
  repositories execute against PostgreSQL.
- Numerical cricket stats (legal balls, overs, run rate, required run rate,
  wickets, boundaries) are computed strictly from stored PostgreSQL data.
- Unsupported questions or SQL/private-data probes return a safe explanatory
  message without executing arbitrary queries or fabricating answers.
- AI provider failures raise ``ServiceUnavailableError`` (HTTP 503).
"""

from __future__ import annotations

import difflib
import json
import logging
import re
from typing import Any, Callable

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.models import Match
from app.repositories import (
    BallRepository,
    InningsRepository,
    MatchRepository,
    PlayerRepository,
    TeamRepository,
)
from app.schemas.ask import AskResponse
from app.services.ai_provider import AIProvider, GeminiAIProvider
from app.services.errors import NotFoundError, ServiceUnavailableError
from app.services.scoring_service import build_scoring_service, overs_display

logger = logging.getLogger(__name__)

_SQL_OR_PRIVATE_PROBE_RE = re.compile(
    r"(\b(select\s+.+\s+from|drop\s+table|delete\s+from|insert\s+into|"
    r"update\s+\w+\s+set|union\s+select|pg_tables|information_schema|"
    r"password_hash|users\.email|alter\s+table|truncate\s+table)\b|--|;\s*\w)",
    re.IGNORECASE,
)

_UNSUPPORTED_ANSWER = (
    "That information is not available. I can only answer match questions "
    "about scores, current batters, top scorers, bowling figures, wickets, "
    "boundaries, recent overs/deliveries, required run rate, and match results."
)

_ASK_SYSTEM_INSTRUCTION = (
    "You are Krikbuzz Live's match assistant. Answer the user's cricket "
    "question concisely and accurately using ONLY the provided JSON facts. "
    "Respond in plain text sentences without Markdown formatting (no **, *, #, or code blocks). "
    "Do not invent statistics, players, or outcomes. Never output SQL."
)


class AskMatchService:
    """Allowlisted fact retrieval + AI natural-language verbalization."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        provider: AIProvider | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings or get_settings()
        self._provider = provider or GeminiAIProvider(self._settings)
        self._allowlisted_queries: dict[str, Callable[[Session, Match], Any]] = {
            "get_match_score": self._get_match_score,
            "get_current_batters": self._get_current_batters,
            "get_top_scorers": self._get_top_scorers,
            "get_bowling_figures": self._get_bowling_figures,
            "get_recent_deliveries": self._get_recent_deliveries,
            "get_innings_summary": self._get_innings_summary,
            "get_required_run_rate": self._get_required_run_rate,
            "get_boundary_counts": self._get_boundary_counts,
            "get_match_result": self._get_match_result,
        }

    # ------------------------------------------------------------------
    # allowlisted read-only query functions
    # ------------------------------------------------------------------
    @staticmethod
    def _team_names(session: Session, match: Match) -> dict[int, str]:
        teams = TeamRepository(session).get_by_ids([match.team_a_id, match.team_b_id])
        return {t.id: t.name for t in teams}

    def _get_match_score(self, session: Session, match: Match) -> dict[str, Any]:
        scoring = build_scoring_service(session, publisher=lambda *_: True)
        sb = scoring.get_scoreboard(match.id, match.external_code)
        teams = self._team_names(session, match)
        innings_rows = InningsRepository(session).list_by_match(match.id)
        innings_meta = {inn.innings_no: inn for inn in innings_rows}
        return {
            "match": match.external_code,
            "format": match.format,
            "status": match.status,
            "venue": match.venue,
            "team_a": teams.get(match.team_a_id),
            "team_b": teams.get(match.team_b_id),
            "innings": [
                {
                    "innings": inn.innings,
                    "batting_team": (
                        teams.get(innings_meta[inn.innings].batting_team_id)
                        if inn.innings in innings_meta
                        else None
                    ),
                    "runs": inn.runs,
                    "wickets": inn.wickets,
                    "overs": inn.overs,
                    "legal_balls": inn.legal_balls,
                    "run_rate": inn.run_rate,
                    "extras": inn.extras.model_dump(),
                }
                for inn in sb.innings
            ],
        }

    def _get_innings_summary(self, session: Session, match: Match) -> list[dict[str, Any]]:
        scoring = build_scoring_service(session, publisher=lambda *_: True)
        sb = scoring.get_scoreboard(match.id, match.external_code)
        teams = self._team_names(session, match)
        innings_rows = InningsRepository(session).list_by_match(match.id)
        by_no = {inn.innings_no: inn for inn in innings_rows}
        summary = []
        for inn_sb in sb.innings:
            inn_row = by_no.get(inn_sb.innings)
            summary.append(
                {
                    "innings": inn_sb.innings,
                    "status": inn_row.status if inn_row else "in_progress",
                    "batting_team": teams.get(inn_row.batting_team_id) if inn_row else None,
                    "bowling_team": teams.get(inn_row.bowling_team_id) if inn_row else None,
                    "target_runs": inn_row.target_runs if inn_row else None,
                    "runs": inn_sb.runs,
                    "wickets": inn_sb.wickets,
                    "overs": inn_sb.overs,
                    "run_rate": inn_sb.run_rate,
                }
            )
        return summary

    def _get_current_batters(self, session: Session, match: Match) -> dict[str, Any]:
        innings_rows = InningsRepository(session).list_by_match(match.id)
        active = next((i for i in innings_rows if i.status == "in_progress"), None)
        target_inn = active or (innings_rows[-1] if innings_rows else None)
        if target_inn is None:
            return {"active_innings": None, "current_batters": []}

        ball_repo = BallRepository(session)
        recent = ball_repo.recent_deliveries_in_innings(target_inn.id, limit=1)
        stats_by_pid = {
            row["player_id"]: row for row in ball_repo.batter_stats(target_inn.id)
        }
        if not recent:
            return {"active_innings": target_inn.innings_no, "current_batters": []}

        last = recent[-1]
        pids = [pid for pid in (last.batter_id, last.non_striker_id) if pid is not None]
        players = {p.id: p.name for p in PlayerRepository(session).get_by_ids(pids)}
        batters = []
        for role, pid in (("striker", last.batter_id), ("non_striker", last.non_striker_id)):
            if pid is None:
                continue
            st = stats_by_pid.get(pid, {})
            batters.append(
                {
                    "role": role,
                    "player": players.get(pid, f"Player {pid}"),
                    "runs": int(st.get("runs", 0)),
                    "balls_faced": int(st.get("balls_faced", 0)),
                    "is_out": bool(st.get("is_out", False)),
                }
            )
        return {"active_innings": target_inn.innings_no, "current_batters": batters}

    def _get_top_scorers(self, session: Session, match: Match) -> list[dict[str, Any]]:
        innings_rows = InningsRepository(session).list_by_match(match.id)
        ball_repo = BallRepository(session)
        all_rows: list[dict[str, Any]] = []
        pids: list[int] = []
        for inn in innings_rows:
            for row in ball_repo.batter_stats(inn.id):
                pids.append(int(row["player_id"]))
                all_rows.append({"innings": inn.innings_no, **row})
        players = {p.id: p.name for p in PlayerRepository(session).get_by_ids(pids)}
        enriched = [
            {
                "innings": r["innings"],
                "player": players.get(int(r["player_id"]), f"Player {r['player_id']}"),
                "runs": int(r["runs"]),
                "balls_faced": int(r["balls_faced"]),
                "is_out": bool(r["is_out"]),
            }
            for r in all_rows
        ]
        enriched.sort(key=lambda r: (-r["runs"], r["balls_faced"]))
        return enriched[:10]

    def _get_bowling_figures(self, session: Session, match: Match) -> list[dict[str, Any]]:
        innings_rows = InningsRepository(session).list_by_match(match.id)
        ball_repo = BallRepository(session)
        all_rows: list[dict[str, Any]] = []
        pids: list[int] = []
        for inn in innings_rows:
            wickets_map = ball_repo.bowler_wickets(inn.id)
            for row in ball_repo.bowler_stats(inn.id):
                pid = int(row["player_id"])
                pids.append(pid)
                balls = int(row["balls"])
                all_rows.append(
                    {
                        "innings": inn.innings_no,
                        "player_id": pid,
                        "balls": balls,
                        "overs": overs_display(balls),
                        "runs_conceded": int(row["runs_conceded"]),
                        "wickets": wickets_map.get(pid, 0),
                    }
                )
        players = {p.id: p.name for p in PlayerRepository(session).get_by_ids(pids)}
        enriched = [
            {
                "innings": r["innings"],
                "bowler": players.get(r["player_id"], f"Player {r['player_id']}"),
                "overs": r["overs"],
                "balls": r["balls"],
                "runs_conceded": r["runs_conceded"],
                "wickets": r["wickets"],
            }
            for r in all_rows
        ]
        enriched.sort(key=lambda r: (-r["wickets"], r["runs_conceded"]))
        return enriched[:10]

    def _get_recent_deliveries(
        self, session: Session, match: Match, limit: int = 10
    ) -> list[dict[str, Any]]:
        innings_rows = InningsRepository(session).list_by_match(match.id)
        active = next((i for i in innings_rows if i.status == "in_progress"), None)
        target_inn = active or (innings_rows[-1] if innings_rows else None)
        if target_inn is None:
            return []
        balls = BallRepository(session).recent_deliveries_in_innings(
            target_inn.id, limit=limit
        )
        pids = [
            pid
            for b in balls
            for pid in (b.batter_id, b.bowler_id, b.player_out_id)
            if pid is not None
        ]
        players = {p.id: p.name for p in PlayerRepository(session).get_by_ids(pids)}
        return [
            {
                "innings": target_inn.innings_no,
                "over": b.over_number,
                "ball_in_over": b.delivery_number_in_over,
                "batter": players.get(b.batter_id),
                "bowler": players.get(b.bowler_id),
                "runs_batter": b.runs_batter,
                "total_runs": b.total_runs,
                "is_legal": b.is_legal,
                "wicket_type": b.wicket_type,
                "player_out": players.get(b.player_out_id) if b.player_out_id else None,
            }
            for b in balls
        ]

    def _get_required_run_rate(self, session: Session, match: Match) -> dict[str, Any]:
        innings_rows = InningsRepository(session).list_by_match(match.id)
        if not innings_rows:
            return {"chase_active": False}
        ball_repo = BallRepository(session)
        last_inn = innings_rows[-1]
        agg = ball_repo.innings_aggregate(last_inn.id)
        runs = int(agg["runs"])
        legal_balls = int(agg["legal_balls"])

        target = last_inn.target_runs
        if target is None and len(innings_rows) >= 2:
            inn1_agg = ball_repo.innings_aggregate(innings_rows[0].id)
            target = int(inn1_agg["runs"]) + 1

        max_legal_balls = match.overs_limit * 6 if match.format != "TEST" else None
        balls_remaining = (
            max(0, max_legal_balls - legal_balls) if max_legal_balls is not None else None
        )
        overs_remaining = (
            overs_display(balls_remaining) if balls_remaining is not None else None
        )
        if target is None:
            return {
                "innings": last_inn.innings_no,
                "chase_active": False,
                "runs": runs,
                "overs": overs_display(legal_balls),
                "legal_balls_remaining": balls_remaining,
                "overs_remaining": overs_remaining,
            }

        runs_needed = max(0, target - runs)
        req_rate = (
            round(runs_needed / (balls_remaining / 6), 2)
            if balls_remaining and balls_remaining > 0
            else None
        )
        return {
            "innings": last_inn.innings_no,
            "chase_active": last_inn.status == "in_progress",
            "target_runs": target,
            "runs_scored": runs,
            "runs_needed": runs_needed,
            "legal_balls_bowled": legal_balls,
            "legal_balls_remaining": balls_remaining,
            "overs_remaining": overs_remaining,
            "required_run_rate": req_rate,
        }

    def _get_boundary_counts(self, session: Session, match: Match) -> list[dict[str, Any]]:
        innings_rows = InningsRepository(session).list_by_match(match.id)
        ball_repo = BallRepository(session)
        teams = self._team_names(session, match)
        out = []
        for inn in innings_rows:
            counts = ball_repo.boundary_counts_by_innings(inn.id)
            out.append(
                {
                    "innings": inn.innings_no,
                    "batting_team": teams.get(inn.batting_team_id),
                    "fours": counts["fours"],
                    "sixes": counts["sixes"],
                    "total_boundaries": counts["fours"] + counts["sixes"],
                }
            )
        return out

    def _get_match_result(self, session: Session, match: Match) -> dict[str, Any]:
        teams = self._team_names(session, match)
        return {
            "match": match.external_code,
            "status": match.status,
            "venue": match.venue,
            "winner": teams.get(match.winner_team_id) if match.winner_team_id else None,
            "result_summary": match.result_summary,
            "toss_winner": (
                teams.get(match.toss_winner_team_id)
                if match.toss_winner_team_id
                else None
            ),
            "toss_decision": match.toss_decision,
        }

    # ------------------------------------------------------------------
    # deterministic category selection
    # ------------------------------------------------------------------
    _FUZZY_TERMS = (
        "scorer",
        "runscorer",
        "highest",
        "leading",
        "match",
        "batter",
        "batters",
        "batsman",
        "batsmen",
        "batting",
        "bowler",
        "bowlers",
        "bowling",
        "wicket",
        "wickets",
        "innings",
        "boundary",
        "boundaries",
        "summary",
        "player",
        "players",
        "winning",
        "winner",
        "target",
        "required",
        "overs",
        "recent",
        "previous",
        "venue",
    )

    @classmethod
    def _normalize_with_fuzzy_terms(cls, question: str) -> str:
        raw_lower = question.lower()
        extras: list[str] = []
        for token in re.findall(r"[a-z]+", raw_lower):
            if len(token) >= 4 and token not in cls._FUZZY_TERMS:
                matches = difflib.get_close_matches(
                    token, cls._FUZZY_TERMS, n=1, cutoff=0.78
                )
                if matches:
                    extras.append(matches[0])
        if not extras:
            return raw_lower
        return f"{raw_lower} {' '.join(extras)}"

    @classmethod
    def select_query_keys(cls, question: str) -> list[str]:
        """Classify question into allowlisted query keys, or [] if unsupported."""
        if _SQL_OR_PRIVATE_PROBE_RE.search(question):
            return []
        q = cls._normalize_with_fuzzy_terms(question)
        keys: list[str] = []
        has_superlative = any(
            tok in q for tok in ("highest", "top", "most", "leading", "best", "maximum", "max")
        )
        if (
            any(tok in q for tok in ("scorer", "runscorer", "most runs", "top batter", "leading batter"))
            or (
                has_superlative
                and any(tok in q for tok in ("run", "runs", "score", "scored", "batter", "batsman", "batsmen", "player", "match"))
            )
        ):
            keys.extend(["get_top_scorers", "get_current_batters", "get_match_score"])
        if any(tok in q for tok in ("currently batting", "on strike", "batting", "batter", "batters", "batsman", "batsmen", "crease", "strike rate")):
            keys.extend(["get_current_batters", "get_top_scorers", "get_match_score"])
        if any(tok in q for tok in ("bowler", "bowlers", "bowling", "most wickets", "wickets taken", "conceded", "economy")):
            keys.extend(["get_bowling_figures", "get_match_score"])
        if any(tok in q for tok in ("needed to win", "required", "target", "overs remain", "balls remain", "overs left", "balls left", "winning", "chasing", "chase", "ahead")):
            keys.extend(["get_required_run_rate", "get_innings_summary", "get_match_result"])
        if any(tok in q for tok in ("boundary", "boundaries", "fours", "sixes", "four", "six")):
            keys.extend(["get_boundary_counts", "get_match_score"])
        if any(tok in q for tok in ("previous over", "last over", "recent", "last ball", "happened", "dismiss", "out")):
            keys.extend(["get_recent_deliveries", "get_innings_summary"])
        if any(tok in q for tok in ("result", "won", "winner", "toss", "venue", "stadium", "ground", "where")):
            keys.extend(["get_match_result", "get_innings_summary"])
        if any(tok in q for tok in ("score", "scored", "runs", "run rate", "wicket", "wickets", "over", "overs", "balls", "extra", "extras", "wide", "wides", "noball", "no-ball", "innings", "match", "team", "teams", "playing", "player", "players", "summary", "status", "detail", "details", "squad")):
            keys.extend(["get_match_score", "get_innings_summary"])

        # Deduplicate preserving order
        seen: set[str] = set()
        return [k for k in keys if not (k in seen or seen.add(k))]

    def _gather_facts_sync(
        self, external_code: str, query_keys: list[str]
    ) -> dict[str, Any]:
        session = self._session_factory()
        try:
            match = MatchRepository(session).get_by_external_code(external_code)
            if match is None:
                raise NotFoundError("match", external_code)
            facts: dict[str, Any] = {}
            for key in query_keys:
                fn = self._allowlisted_queries[key]
                facts[key] = fn(session, match)
            return facts
        finally:
            session.close()

    def _ensure_match_exists_sync(self, external_code: str) -> None:
        session = self._session_factory()
        try:
            if MatchRepository(session).get_by_external_code(external_code) is None:
                raise NotFoundError("match", external_code)
        finally:
            session.close()

    async def ask(self, *, external_code: str, question: str) -> AskResponse:
        """Answer a natural-language question grounded in allowlisted DB facts."""
        query_keys = self.select_query_keys(question)
        if not query_keys:
            await run_in_threadpool(self._ensure_match_exists_sync, external_code)
            return AskResponse(answer=_UNSUPPORTED_ANSWER)

        facts = await run_in_threadpool(
            self._gather_facts_sync, external_code, query_keys
        )
        prompt = (
            f"Question: {question}\n\n"
            f"Grounded match facts (JSON):\n{json.dumps(facts, separators=(',', ':'))}"
        )
        answer = await self._provider.generate_text(
            model=self._settings.ai_ask_model,
            system_instruction=_ASK_SYSTEM_INSTRUCTION,
            prompt=prompt,
            timeout_seconds=self._settings.ai_timeout_seconds,
        )
        cleaned = " ".join(answer.split()).strip()
        if not cleaned:
            raise ServiceUnavailableError("AI assistant returned empty answer")
        return AskResponse(answer=cleaned)
