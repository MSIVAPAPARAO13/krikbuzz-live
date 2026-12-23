"""Idempotent demo-match seeding.

Deterministic, fictional reference data (two teams, eleven players each)
plus the required public match identifier ``external_code='demo'``.

Safety and idempotency:
- Seeding never runs during application startup; callers must invoke
  ``seed_demo_match`` explicitly with ``confirm=True``. ``dry_run=True``
  performs read-only inspection and writes nothing.
- Existing rows are reused by their unique identifiers (team names/short
  names, team-scoped player names, match external code, squad anchor and
  innings number). Duplicate rows are never created.
- A soft-deleted demo match is restored by clearing ``deleted_at`` (the
  existing restoration policy); no second row with the same code is created.
- Any mismatch between existing rows and the expected setup raises
  DemoSeedConflictError and writes nothing, leaving the transaction rolled
  back and the session usable.
"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Innings, Match, MatchPlayer, MatchTeam, Player, Team
from app.repositories import (
    InningsRepository,
    MatchPlayerRepository,
    MatchRepository,
    PlayerRepository,
    TeamRepository,
)
from app.services.errors import DemoSeedConflictError

DEMO_EXTERNAL_CODE = "demo"

_TEAM_A = ("Coastal Cyclones", "CCY")
_TEAM_B = ("Desert Dynamos", "DDY")

_PLAYERS_A = (
    "Aarav Sehwag",
    "Rohan Kapadia",
    "Ishan Menon",
    "Kabir Rana",
    "Vivaan Dara",
    "Neel Bhatt",
    "Arjun Kale",
    "Dhruv Sarna",
    "Samar Vaid",
    "Yash Thakur",
    "Zorawar Nair",
)
_PLAYERS_B = (
    "Bhavya Rao",
    "Chetan Gokhale",
    "Devansh Pathak",
    "Farid Malhotra",
    "Girik Solanki",
    "Harsh Waghela",
    "Imran Qureshi",
    "Jayant Bose",
    "Kunal Chandra",
    "Lokesh Sabharwal",
    "Manav Tikku",
)


@dataclass(frozen=True)
class DemoSeedReport:
    database: str
    dry_run: bool
    teams_created: int
    players_created: int
    match_created: bool
    match_restored: bool
    squad_members_created: int
    innings_created: int

    @property
    def writes_performed(self) -> bool:
        return bool(
            self.teams_created
            or self.players_created
            or self.match_created
            or self.match_restored
            or self.squad_members_created
            or self.innings_created
        )


def _team_plan(session: Session):
    team_repository = TeamRepository(session)
    plans = []
    for name, short_name, players in (
        (_TEAM_A[0], _TEAM_A[1], _PLAYERS_A),
        (_TEAM_B[0], _TEAM_B[1], _PLAYERS_B),
    ):
        existing = team_repository.get_by_name(name)
        if existing is None:
            plans.append(
                {
                    "team": None,
                    "name": name,
                    "short_name": short_name,
                    "players": players,
                }
            )
            continue
        if existing.short_name != short_name:
            raise DemoSeedConflictError()
        plans.append(
            {"team": existing, "name": name, "short_name": short_name, "players": players}
        )
    return plans, team_repository


def _player_plan(session: Session, team, names) -> list[Player]:
    player_repository = PlayerRepository(session)
    players = []
    for name in names:
        player = player_repository.get_by_team_and_name(team.id, name)
        if player is None:
            players.append(player)
            continue
        if player.team_id != team.id:
            raise DemoSeedConflictError()
        players.append(player)
    return players


def seed_demo_match(session: Session, *, confirm: bool = False, dry_run: bool = False):
    """Seed or inspect the demo match; returns a DemoSeedReport."""
    database = session.get_bind().url.database
    if dry_run and confirm:
        raise ValueError("dry-run and confirm are mutually exclusive")
    if not dry_run and not confirm:
        raise ValueError("demo seeding requires explicit confirmation")

    team_plans, team_repository = _team_plan(session)
    player_repository = PlayerRepository(session)
    match_repository = MatchRepository(session)
    squad_repository = MatchPlayerRepository(session)
    innings_repository = InningsRepository(session)

    teams_created = 0
    players_created = 0
    squad_created = 0
    innings_created = 0
    match_created = False
    match_restored = False

    resolved_teams = []
    resolved_players = {}
    try:
        for plan in team_plans:
            team = plan["team"]
            if team is None:
                if dry_run:
                    team = None
                else:
                    session.add(
                        Team(name=plan["name"], short_name=plan["short_name"])
                    )
                    session.flush()
                    team = team_repository.get_by_name(plan["name"])
                    teams_created += 1
            resolved_teams.append(team)
            resolved_players[plan["name"]] = []

        if not dry_run:
            for plan, team in zip(team_plans, resolved_teams):
                for player_name in plan["players"]:
                    player = player_repository.get_by_team_and_name(
                        team.id, player_name
                    )
                    if player is None:
                        session.add(Player(team_id=team.id, name=player_name))
                        session.flush()
                        player = player_repository.get_by_team_and_name(
                            team.id, player_name
                        )
                        players_created += 1
                    elif player.team_id != team.id:
                        raise DemoSeedConflictError()
                    resolved_players[plan["name"]].append(player)

        match = match_repository.get_by_external_code(
            DEMO_EXTERNAL_CODE, include_deleted=True
        )
        team_a, team_b = resolved_teams
        if match is None:
            if dry_run:
                match_created = True
            else:
                session.add(
                    Match(
                        external_code=DEMO_EXTERNAL_CODE,
                        format="T20",
                        status="live",
                        team_a_id=team_a.id,
                        team_b_id=team_b.id,
                        overs_limit=20,
                        venue="Krikbuzz Demo Arena",
                    )
                )
                session.flush()
                match = match_repository.get_by_external_code(
                    DEMO_EXTERNAL_CODE, include_deleted=False
                )
                session.add_all(
                    [
                        MatchTeam(match_id=match.id, team_id=team_a.id),
                        MatchTeam(match_id=match.id, team_id=team_b.id),
                    ]
                )
                session.flush()
                match_created = True
        else:
            if match.format != "T20" or set(
                (match.team_a_id, match.team_b_id)
            ) != {team_a.id, team_b.id}:
                raise DemoSeedConflictError()
            if match.deleted_at is not None:
                if dry_run:
                    match_restored = True
                else:
                    match.deleted_at = None
                    session.flush()
                    match_restored = True

        if not dry_run:
            for team, players in zip(
                resolved_teams,
                [resolved_players[_TEAM_A[0]], resolved_players[_TEAM_B[0]]],
            ):
                for index, player in enumerate(players):
                    member = squad_repository.get_squad_member(match.id, player.id)
                    if member is not None:
                        if member.team_id != team.id:
                            raise DemoSeedConflictError()
                        continue
                    session.add(
                        MatchPlayer(
                            match_id=match.id,
                            team_id=team.id,
                            player_id=player.id,
                            role_in_match="all_rounder",
                            is_captain=index == 0,
                            is_wicket_keeper=index == 1,
                        )
                    )
                    session.flush()
                    squad_created += 1

            expected_innings = (
                (1, team_a.id, team_b.id),
                (2, team_b.id, team_a.id),
            )
            for number, batting, bowling in expected_innings:
                innings = innings_repository.get_by_match_and_number(
                    match.id, number
                )
                if innings is not None:
                    if (innings.batting_team_id, innings.bowling_team_id) != (
                        batting,
                        bowling,
                    ):
                        raise DemoSeedConflictError()
                    continue
                session.add(
                    Innings(
                        match_id=match.id,
                        innings_no=number,
                        batting_team_id=batting,
                        bowling_team_id=bowling,
                    )
                )
                session.flush()
                innings_created += 1

        if dry_run:
            session.rollback()
        else:
            session.commit()
    except (IntegrityError, DemoSeedConflictError):
        session.rollback()
        raise

    return DemoSeedReport(
        database=database,
        dry_run=dry_run,
        teams_created=teams_created,
        players_created=players_created,
        match_created=match_created,
        match_restored=match_restored,
        squad_members_created=squad_created,
        innings_created=innings_created,
    )
