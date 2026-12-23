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
from app.schemas.chat import ChatHistoryResponse, ChatMessageCreate, ChatMessagePublic
from app.schemas.common import ORMModel, PaginationMeta
from app.schemas.innings import (
    InningsCreate,
    InningsListResponse,
    InningsPublic,
    InningsStatus,
)
from app.schemas.leaderboard import LeaderboardEntry, LeaderboardResponse
from app.schemas.match import (
    MatchCreate,
    MatchFormat,
    MatchListResponse,
    MatchPublic,
    MatchStatus,
    MatchUpdate,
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
from app.schemas.squad import (
    SquadMemberCreate,
    SquadMemberPublic,
    SquadMemberUpdate,
    SquadResponse,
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
    "ChatHistoryResponse",
    "ChatMessageCreate",
    "ChatMessagePublic",
    "ExtrasSchema",
    "ExtrasTotals",
    "InningsCreate",
    "InningsListResponse",
    "InningsPublic",
    "InningsScoreboard",
    "InningsStatus",
    "LeaderboardEntry",
    "LeaderboardResponse",
    "LoginRequest",
    "MatchCreate",
    "MatchFormat",
    "MatchListResponse",
    "MatchPublic",
    "MatchScoreboard",
    "MatchStatus",
    "MatchUpdate",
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
    "SquadMemberCreate",
    "SquadMemberPublic",
    "SquadMemberUpdate",
    "SquadResponse",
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
