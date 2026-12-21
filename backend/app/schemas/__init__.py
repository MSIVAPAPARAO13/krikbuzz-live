"""Pydantic v2 API contracts for Krikbuzz Live (Phase 2 Step 3).

Schemas are deliberately decoupled from SQLAlchemy models: nothing in this
package imports ``app.models``, so request/response validation can evolve
independently of persistence. Public identifiers follow the agreed API
(match external codes such as ``demo``, innings numbers, string prediction
buckets); numeric database bucket values are mapped by
``app.schemas.prediction`` helpers only.
"""

from app.schemas.ask import AskRequest, AskResponse
from app.schemas.auth import (
    AuthUserResponse,
    LoginRequest,
    SignupRequest,
    TokenResponse,
)
from app.schemas.ball import (
    BallEvent,
    BallStreamEvent,
    ExtrasSchema,
    PenaltyEvent,
    WicketSchema,
    WicketType,
)
from app.schemas.chat import ChatMessageCreate, ChatMessagePublic
from app.schemas.common import ORMModel, PaginationMeta
from app.schemas.innings import InningsPublic, InningsStatus
from app.schemas.leaderboard import LeaderboardEntry, LeaderboardResponse
from app.schemas.match import (
    MatchFormat,
    MatchListResponse,
    MatchPublic,
    MatchStatus,
    TossDecision,
)
from app.schemas.player import PlayerPublic, PlayerRole
from app.schemas.prediction import (
    PredictionBucket,
    PredictionCreate,
    PredictionPublic,
    PredictionStatus,
    from_db_bucket,
    to_db_bucket,
)
from app.schemas.scoreboard import (
    BatterStatLine,
    BowlerStatLine,
    ExtrasTotals,
    InningsScoreboard,
    MatchScoreboard,
)
from app.schemas.team import TeamPublic
from app.schemas.user import UserPublic, UserRole

__all__ = [
    "AskRequest",
    "AskResponse",
    "AuthUserResponse",
    "BallEvent",
    "BallStreamEvent",
    "BatterStatLine",
    "BowlerStatLine",
    "ChatMessageCreate",
    "ChatMessagePublic",
    "ExtrasSchema",
    "ExtrasTotals",
    "InningsPublic",
    "InningsScoreboard",
    "InningsStatus",
    "LeaderboardEntry",
    "LeaderboardResponse",
    "LoginRequest",
    "MatchFormat",
    "MatchListResponse",
    "MatchPublic",
    "MatchScoreboard",
    "MatchStatus",
    "ORMModel",
    "PaginationMeta",
    "PenaltyEvent",
    "PlayerPublic",
    "PlayerRole",
    "PredictionBucket",
    "PredictionCreate",
    "PredictionPublic",
    "PredictionStatus",
    "SignupRequest",
    "TeamPublic",
    "TokenResponse",
    "TossDecision",
    "UserPublic",
    "UserRole",
    "WicketSchema",
    "WicketType",
    "from_db_bucket",
    "to_db_bucket",
]
