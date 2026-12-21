"""Scoreboard response contracts.

These schemas only shape the payloads; every value is computed by future
scoreboard services from the balls event log. Stored concepts kept distinct:
runs/wickets/overs, legal balls, batter runs and balls faced, bowler runs
conceded and balls bowled, and extras including penalties.
"""

from pydantic import BaseModel, Field

from app.schemas.ball import WicketType  # noqa: F401  (shared value set)


class ExtrasTotals(BaseModel):
    """Extras breakdown for an innings, penalty runs reported separately."""

    wides: int = Field(ge=0)
    noballs: int = Field(ge=0)
    byes: int = Field(ge=0)
    leg_byes: int = Field(ge=0)
    penalties: int = Field(ge=0)


class BatterStatLine(BaseModel):
    """Batting statistics for one player in one innings."""

    player_id: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    runs: int = Field(ge=0)
    balls_faced: int = Field(ge=0)
    is_out: bool = False


class BowlerStatLine(BaseModel):
    """Bowling statistics for one player in one innings."""

    player_id: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    balls: int = Field(ge=0, description="legal balls bowled")
    runs_conceded: int = Field(ge=0)


class InningsScoreboard(BaseModel):
    """Scoreboard state of a single innings."""

    innings: int = Field(ge=1, le=4)
    runs: int = Field(ge=0)
    wickets: int = Field(ge=0, description="excludes retired hurt")
    legal_balls: int = Field(ge=0)
    overs: str = Field(pattern=r"^\d+\.\d$", description="e.g. '12.3'")
    run_rate: float = Field(ge=0)
    extras: ExtrasTotals
    batters: list[BatterStatLine] = Field(default_factory=list)
    bowlers: list[BowlerStatLine] = Field(default_factory=list)


class MatchScoreboard(BaseModel):
    """Scoreboard payload for a match (one entry per innings)."""

    match: str = Field(min_length=1, max_length=30, description="external code")
    innings: list[InningsScoreboard] = Field(min_length=1)
