"""Pydantic schema contract tests (Phase 2 Step 3).

Validation-only: no database access, no ORM writes, no endpoints. ORM
serialisation is exercised against lightweight attribute objects, which is
exactly what ``from_attributes`` reads.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas import (
    AskRequest,
    AskResponse,
    AuthUserResponse,
    BallEvent,
    BallStreamEvent,
    ChatMessageCreate,
    ChatMessagePublic,
    ExtrasTotals,
    InningsPublic,
    InningsScoreboard,
    LeaderboardEntry,
    LeaderboardResponse,
    LoginRequest,
    MatchPublic,
    MatchScoreboard,
    PaginationMeta,
    PenaltyEvent,
    PlayerPublic,
    PredictionCreate,
    PredictionPublic,
    SignupRequest,
    TeamPublic,
    TokenResponse,
    UserPublic,
    from_db_bucket,
    to_db_bucket,
)

TEAM_A = {"id": 1, "name": "Alpha Kings", "short_name": "ALK"}
TEAM_B = {"id": 2, "name": "Beta Blasters", "short_name": "BEB"}


# ---------------------------------------------------------------- auth/user
def test_valid_signup_request():
    payload = SignupRequest(
        email="fan@example.com", password="password123", name="Ravi"
    )
    assert payload.email == "fan@example.com"
    assert payload.name == "Ravi"


def test_invalid_signup_email_is_rejected():
    with pytest.raises(ValidationError) as excinfo:
        SignupRequest(email="not-an-email", password="password123", name="Ravi")
    assert "email" in str(excinfo.value)


def test_missing_signup_fields_are_rejected():
    with pytest.raises(ValidationError) as excinfo:
        SignupRequest(email="fan@example.com", password="password123")
    assert "name" in str(excinfo.value)


def test_short_password_is_rejected():
    with pytest.raises(ValidationError) as excinfo:
        SignupRequest(email="fan@example.com", password="short", name="Ravi")
    assert "password" in str(excinfo.value)


def test_public_signup_cannot_assign_admin_role():
    with pytest.raises(ValidationError) as excinfo:
        SignupRequest(
            email="fan@example.com",
            password="password123",
            name="Ravi",
            role="admin",
        )
    assert "role" in str(excinfo.value)


def test_whitespace_only_password_is_rejected():
    with pytest.raises(ValidationError):
        SignupRequest(email="fan@example.com", password="        ", name="Ravi")
    with pytest.raises(ValidationError):
        SignupRequest(email="fan@example.com", password="\t\n  ", name="Ravi")
    with pytest.raises(ValidationError):
        LoginRequest(email="fan@example.com", password="   ")
    with pytest.raises(ValidationError):
        LoginRequest(email="fan@example.com", password="")


def test_valid_password_with_surrounding_whitespace_is_preserved_exactly():
    raw = "  password123  "
    signup = SignupRequest(email="fan@example.com", password=raw, name="Ravi")
    assert signup.password == raw
    login = LoginRequest(email="fan@example.com", password=raw)
    assert login.password == raw
    embedded = "pass word\t123"
    assert SignupRequest(
        email="fan@example.com", password=embedded, name="Ravi"
    ).password == embedded
    dumped = signup.model_dump()
    assert dumped["password"] == raw


def test_password_length_validation_still_applies():
    with pytest.raises(ValidationError):
        SignupRequest(email="fan@example.com", password="short", name="Ravi")
    with pytest.raises(ValidationError):
        SignupRequest(
            email="fan@example.com", password="x" * 129, name="Ravi"
        )


def test_login_request_validates_fields():
    assert LoginRequest(
        email="fan@example.com", password="password123"
    ).password == "password123"
    with pytest.raises(ValidationError):
        LoginRequest(email="fan@example.com")
    with pytest.raises(ValidationError):
        LoginRequest(email="fan@example.com", password="", extra_field="x")


def test_user_response_never_exposes_password_hash():
    orm_user = SimpleNamespace(
        id=7,
        email="fan@example.com",
        display_name="Ravi",
        role="fan",
        is_active=True,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        password_hash="argon2id-secret",
    )
    public = UserPublic.model_validate(orm_user)
    dumped = public.model_dump()
    assert "password_hash" not in dumped
    assert dumped["display_name"] == "Ravi" and dumped["role"] == "fan"


def test_token_response_shape():
    token = TokenResponse(
        token="jwt-value",
        user={
            "id": 7,
            "email": "fan@example.com",
            "name": "Ravi",
            "role": "fan",
        },
    )
    payload = token.model_dump()
    assert set(payload) == {"token", "user"}
    assert payload["user"]["email"] == "fan@example.com"
    assert payload["user"]["name"] == "Ravi"
    assert set(payload["user"]) == {"id", "email", "name", "role"}


# ------------------------------------------------------------ match/innings
def test_valid_match_schema():
    match = MatchPublic(
        id="demo",
        format="T20",
        status="live",
        team_a=TEAM_A,
        team_b=TEAM_B,
        venue="Wankhede Stadium",
        overs_limit=20,
    )
    assert match.id == "demo"
    assert match.team_a.short_name == "ALK"


def test_invalid_match_enum_values_are_rejected():
    with pytest.raises(ValidationError):
        MatchPublic(
            id="demo",
            format="FIVE5",
            status="live",
            team_a=TEAM_A,
            team_b=TEAM_B,
            overs_limit=20,
        )
    with pytest.raises(ValidationError):
        MatchPublic(
            id="demo",
            format="T20",
            status="paused",
            team_a=TEAM_A,
            team_b=TEAM_B,
            overs_limit=20,
        )


def test_valid_innings_schema():
    innings = InningsPublic(
        innings=2,
        batting_team=TEAM_B,
        bowling_team=TEAM_A,
        target_runs=151,
        status="in_progress",
    )
    assert innings.target_runs == 151
    with pytest.raises(ValidationError):
        InningsPublic(
            innings=5,
            batting_team=TEAM_B,
            bowling_team=TEAM_A,
            status="in_progress",
        )
    with pytest.raises(ValidationError):
        InningsPublic(
            innings=1,
            batting_team=TEAM_B,
            bowling_team=TEAM_A,
            target_runs=0,
            status="in_progress",
        )


# --------------------------------------------------------------------- balls
def _delivery(**overrides):
    payload = {
        "sequence": 37,
        "innings": 1,
        "over": 7,
        "delivery_number_in_over": 2,
        "batter_id": 11,
        "non_striker_id": 12,
        "bowler_id": 21,
        "runs_batter": 4,
        "total_runs": 4,
    }
    payload.update(overrides)
    return payload


def test_ball_schema_legal_delivery():
    event = BallEvent(**_delivery())
    assert event.delivery_number_in_over == 2
    assert event.extras.wides == 0
    assert event.total_runs == 4


def test_ball_schema_wide_and_no_ball():
    wide = BallEvent(
        **_delivery(
            delivery_number_in_over=3,
            runs_batter=0,
            extras={"wides": 1},
            total_runs=1,
        )
    )
    assert wide.extras.wides == 1 and wide.runs_batter == 0
    no_ball = BallEvent(
        **_delivery(
            delivery_number_in_over=4,
            extras={"noballs": 1},
            runs_batter=2,
            total_runs=3,
        )
    )
    assert no_ball.extras.noballs == 1 and no_ball.runs_batter == 2


def test_ball_schema_rejects_negative_runs_and_bad_ordinal():
    with pytest.raises(ValidationError):
        BallEvent(**_delivery(runs_batter=-1))
    with pytest.raises(ValidationError):
        BallEvent(**_delivery(delivery_number_in_over=0))


def test_standalone_penalty_event_representation():
    penalty = PenaltyEvent(
        sequence=38,
        innings=1,
        over=7,
        penalty_runs=5,
        scoring_team_id=1,
        scoring_team_name="Alpha Kings",
    )
    assert penalty.penalty_runs == 5

    stream_penalty = BallStreamEvent(
        event="penalty",
        penalty=penalty.model_dump(),
    )
    assert stream_penalty.penalty.penalty_runs == 5

    stream_delivery = BallStreamEvent(
        event="delivery", delivery=_delivery()
    )
    assert stream_delivery.delivery.over == 7

    with pytest.raises(ValidationError):
        PenaltyEvent(
            sequence=39,
            innings=1,
            over=7,
            penalty_runs=0,
            scoring_team_id=1,
        )


def test_ball_stream_event_accepts_exactly_one_branch():
    delivery_payload = _delivery()
    penalty_payload = {
        "sequence": 38,
        "innings": 1,
        "over": 7,
        "penalty_runs": 5,
        "scoring_team_id": 1,
    }

    stream_delivery = BallStreamEvent(event="delivery", delivery=delivery_payload)
    assert stream_delivery.delivery.over == 7 and stream_delivery.penalty is None

    stream_penalty = BallStreamEvent(event="penalty", penalty=penalty_payload)
    assert stream_penalty.penalty.penalty_runs == 5
    assert stream_penalty.delivery is None


def test_ball_stream_event_rejects_invalid_combinations():
    delivery_payload = _delivery()
    penalty_payload = {
        "sequence": 38,
        "innings": 1,
        "over": 7,
        "penalty_runs": 5,
        "scoring_team_id": 1,
    }

    # Missing both payloads.
    with pytest.raises(ValidationError):
        BallStreamEvent(event="delivery", delivery=None, penalty=None)
    with pytest.raises(ValidationError):
        BallStreamEvent(event="penalty", penalty=None, delivery=None)

    # Both payloads supplied.
    with pytest.raises(ValidationError):
        BallStreamEvent(
            event="delivery",
            delivery=delivery_payload,
            penalty=penalty_payload,
        )
    with pytest.raises(ValidationError):
        BallStreamEvent(
            event="penalty",
            penalty=penalty_payload,
            delivery=delivery_payload,
        )

    # Payload contradicts the discriminator.
    with pytest.raises(ValidationError):
        BallStreamEvent(event="penalty", delivery=delivery_payload)
    with pytest.raises(ValidationError):
        BallStreamEvent(event="delivery", penalty=penalty_payload)

    # Invalid discriminator value.
    with pytest.raises(ValidationError):
        BallStreamEvent(event="timeout", delivery=delivery_payload)

    # Invalid nested payload still fails field validation.
    broken_delivery = dict(delivery_payload)
    broken_delivery["delivery_number_in_over"] = 0
    with pytest.raises(ValidationError):
        BallStreamEvent(event="delivery", delivery=broken_delivery)


# ---------------------------------------------------------------- scoreboard
def test_scoreboard_serialization():
    scoreboard = MatchScoreboard(
        match="demo",
        innings=[
            InningsScoreboard(
                innings=1,
                runs=145,
                wickets=3,
                legal_balls=75,
                overs="12.3",
                run_rate=11.6,
                extras=ExtrasTotals(
                    wides=4, noballs=2, byes=1, leg_byes=3, penalties=5
                ),
                batters=[
                    {
                        "player_id": 11,
                        "name": "Opener One",
                        "runs": 58,
                        "balls_faced": 31,
                        "is_out": True,
                    }
                ],
                bowlers=[
                    {
                        "player_id": 21,
                        "name": "Speedster",
                        "balls": 24,
                        "runs_conceded": 41,
                    }
                ],
            )
        ],
    )
    payload = scoreboard.model_dump()
    assert payload["match"] == "demo"
    assert payload["innings"][0]["overs"] == "12.3"
    assert payload["innings"][0]["extras"]["penalties"] == 5
    assert payload["innings"][0]["batters"][0]["is_out"] is True
    with pytest.raises(ValidationError):
        InningsScoreboard(
            innings=1,
            runs=0,
            wickets=-1,
            legal_balls=6,
            overs="12.34",
            run_rate=0.0,
            extras=ExtrasTotals(
                wides=0, noballs=0, byes=0, leg_byes=0, penalties=0
            ),
        )


# --------------------------------------------------------------- predictions
def test_valid_prediction_bucket_values():
    for bucket in ("0-5", "6-10", "11+"):
        request = PredictionCreate(innings=1, over=7, bucket=bucket)
        assert request.bucket == bucket
    assert to_db_bucket("0-5") == 1
    assert from_db_bucket(3) == "11+"
    public = PredictionPublic(innings=1, over=7, bucket="6-10", status="locked")
    assert public.points == 0


def test_invalid_prediction_bucket_is_rejected():
    with pytest.raises(ValidationError):
        PredictionCreate(innings=1, over=7, bucket="12-20")
    with pytest.raises(ValidationError):
        PredictionCreate(innings=1, over=0, bucket="11+")
    with pytest.raises(ValidationError):
        PredictionCreate(innings=9, over=7, bucket="11+")
    with pytest.raises(ValueError):
        to_db_bucket("12-20")
    with pytest.raises(ValueError):
        from_db_bucket(4)


# ---------------------------------------------------------------------- chat
def test_chat_empty_text_is_rejected():
    with pytest.raises(ValidationError):
        ChatMessageCreate(text="   ")
    with pytest.raises(ValidationError):
        ChatMessageCreate(text="")


def test_chat_maximum_length_is_enforced():
    assert ChatMessageCreate(text="a" * 500).text == "a" * 500
    with pytest.raises(ValidationError):
        ChatMessageCreate(text="a" * 501)
    message = ChatMessagePublic(
        message_id=9,
        user="Ravi",
        text="What an over!",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    assert message.text == "What an over!"


# ----------------------------------------------------------------- ask match
def test_ask_match_question_validation():
    assert AskRequest(question="  Who scored the fastest fifty?  ").question == (
        "Who scored the fastest fifty?"
    )
    with pytest.raises(ValidationError):
        AskRequest(question="   ")
    with pytest.raises(ValidationError):
        AskRequest(question="")
    assert AskResponse(answer="Ravi scored it.").answer.startswith("Ravi")


# ------------------------------------------------- leaderboard and pagination
def test_leaderboard_and_pagination_schemas():
    board = LeaderboardResponse(
        entries=[
            LeaderboardEntry(
                rank=1,
                user_id=7,
                display_name="Ravi",
                points=43,
                exact_hits=3,
                adjacent_hits=13,
                total_predictions=20,
            )
        ],
        meta=PaginationMeta(page=1, page_size=10, total=1),
    )
    payload = board.model_dump()
    assert payload["entries"][0]["points"] == 43
    assert payload["meta"]["page_size"] == 10
    with pytest.raises(ValidationError):
        LeaderboardEntry(
            rank=0, user_id=7, display_name="Ravi", points=1
        )


# --------------------------------------------------------- ORM serialisation
def test_orm_serialisation_for_reference_schemas():
    team = TeamPublic.model_validate(
        SimpleNamespace(id=1, name="Alpha Kings", short_name="ALK")
    )
    player = PlayerPublic.model_validate(
        SimpleNamespace(
            id=11,
            name="Opener One",
            role="batter",
            batting_style="Right-hand bat",
            bowling_style=None,
            team_id=1,
        )
    )
    assert team.short_name == "ALK"
    assert player.role == "batter" and player.team_id == 1
