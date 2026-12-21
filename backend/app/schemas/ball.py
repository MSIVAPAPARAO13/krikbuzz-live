"""Ball-by-ball event contracts.

Two distinct event kinds are represented:

- ``BallEvent``: a delivery attempt (legal, wide or no-ball). It carries the
  attempted-delivery ordinal ``delivery_number_in_over`` (wides and no-balls
  included in the count of attempts); this ordinal is positioning metadata,
  never a legal-ball count, and clients must never derive displayed overs
  from it.
- ``PenaltyEvent``: a standalone scoring event with ``penalty_runs > 0`` and
  the team the runs are awarded to (batting or fielding side).

Extras are modelled as a nested object without the penalty bucket, because
penalties never belong to deliveries by database constraint.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

WicketType = Literal[
    "bowled",
    "caught",
    "caught_behind",
    "lbw",
    "run_out",
    "stumped",
    "hit_wicket",
    "retired_hurt",
    "retired_out",
    "obstructing_the_field",
]


class ExtrasSchema(BaseModel):
    """Extras recorded on a delivery (penalty events excluded by design)."""

    wides: int = Field(default=0, ge=0)
    noballs: int = Field(default=0, ge=0)
    byes: int = Field(default=0, ge=0)
    leg_byes: int = Field(default=0, ge=0)


class WicketSchema(BaseModel):
    """Dismissal or retirement recorded on a delivery."""

    type: WicketType
    player_out_id: int | None = Field(default=None, ge=1)
    fielder_id: int | None = Field(default=None, ge=1)


class BallEvent(BaseModel):
    """A single delivery attempt in the replay stream."""

    model_config = ConfigDict(populate_by_name=True)

    sequence: int = Field(ge=1, description="per-match increasing event number")
    innings: int = Field(ge=1, le=4)
    over: int = Field(ge=1)
    delivery_number_in_over: int = Field(
        ge=1,
        description="attempted-delivery ordinal within the over; wides and "
        "no-balls occupy positions; NOT a legal-ball count",
    )
    batter_id: int = Field(ge=1)
    non_striker_id: int = Field(ge=1)
    bowler_id: int = Field(ge=1)
    runs_batter: int = Field(ge=0)
    extras: ExtrasSchema = ExtrasSchema()
    total_runs: int = Field(ge=0)
    wicket: WicketSchema | None = None
    commentary: str | None = None


class PenaltyEvent(BaseModel):
    """A standalone penalty scoring event in the replay stream."""

    sequence: int = Field(ge=1)
    innings: int = Field(ge=1, le=4)
    over: int = Field(ge=1)
    penalty_runs: int = Field(gt=0)
    scoring_team_id: int = Field(ge=1, description="team awarded the penalty runs")
    scoring_team_name: str | None = Field(default=None, min_length=1, max_length=100)


class BallStreamEvent(BaseModel):
    """Replay event union for /api/matches/:id/balls payloads.

    Exactly one payload branch is valid, selected by the ``event``
    discriminator, preserving the agreed external shape
    ``{"event": "delivery", "delivery": {...}}`` /
    ``{"event": "penalty", "penalty": {...}}``. The after-validator rejects:
    a missing payload, both payloads, or a payload that contradicts the
    discriminator. (A Pydantic tagged/discriminated union was considered;
    it cannot express this wrapper shape with sibling optional fields
    without restructuring the agreed contract.)
    """

    event: Literal["delivery", "penalty"]
    delivery: BallEvent | None = None
    penalty: PenaltyEvent | None = None

    @model_validator(mode="after")
    def _exactly_one_payload(self) -> "BallStreamEvent":
        if self.event == "delivery":
            if self.delivery is None:
                raise ValueError("event 'delivery' requires a delivery payload")
            if self.penalty is not None:
                raise ValueError("event 'delivery' must not carry a penalty payload")
        else:
            if self.penalty is None:
                raise ValueError("event 'penalty' requires a penalty payload")
            if self.delivery is not None:
                raise ValueError("event 'penalty' must not carry a delivery payload")
        return self
