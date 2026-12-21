"""SQLAlchemy ORM models for Krikbuzz Live (Phase 2 approved schema).

Importing this package registers all ten approved tables on the shared Base
metadata. Alembic's future env.py must target ``Base.metadata`` so
autogenerate sees the complete schema.
"""

from app.models.base import Base
from app.models.ball import Ball
from app.models.chat_message import ChatMessage
from app.models.innings import Innings
from app.models.match import Match, MatchTeam
from app.models.player import MatchPlayer, Player
from app.models.prediction import Prediction
from app.models.team import Team
from app.models.user import User

__all__ = [
    "Base",
    "User",
    "Team",
    "Player",
    "Match",
    "MatchTeam",
    "MatchPlayer",
    "Innings",
    "Ball",
    "Prediction",
    "ChatMessage",
]
