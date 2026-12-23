"""Service-layer domain exceptions.

Routers translate these into HTTP responses later; services themselves never
import FastAPI, keeping business logic transport-agnostic.
"""


class NotFoundError(LookupError):
    """A referenced entity does not exist (or is soft-deleted)."""

    def __init__(self, entity: str, identifier: object) -> None:
        self.entity = entity
        self.identifier = identifier
        super().__init__(f"{entity} not found: {identifier!r}")


class DuplicateEmailError(ValueError):
    """Signup attempted to register an email that is already taken."""

    def __init__(self) -> None:
        # Deliberately generic: no email material is echoed, matching the
        # enumeration-resistance policy used for login errors.
        super().__init__("an account with this email already exists")


class InvalidCredentialsError(PermissionError):
    """Login failed; the email/password pair is not valid.

    Unknown email and wrong password raise the same error so callers cannot
    distinguish them; no credentials are included in the message.
    """

    def __init__(self) -> None:
        super().__init__("invalid email or password")


class DuplicateTeamError(ValueError):
    """Team creation used a name or short name that is already taken."""

    def __init__(self) -> None:
        # Generic on purpose: no reference-data value is echoed.
        super().__init__("a team with this name or short name already exists")


class DuplicatePlayerError(ValueError):
    """A team already has a registered player with this name."""

    def __init__(self) -> None:
        # Generic on purpose: no reference-data value is echoed.
        super().__init__("a player with this name already exists for this team")


class DuplicateMatchError(ValueError):
    """A match already owns the requested public external code."""

    def __init__(self) -> None:
        super().__init__("a match with this external code already exists")


class InvalidMatchTeamsError(ValueError):
    """Match participation requires two distinct teams."""

    def __init__(self) -> None:
        super().__init__("a match requires two distinct participating teams")


class DuplicateSquadMemberError(ValueError):
    """A player is already part of the match squad."""

    def __init__(self) -> None:
        super().__init__("this player is already part of the match squad")


class InvalidSquadAssignmentError(ValueError):
    """A squad member cannot be assigned to the requested team."""

    def __init__(self) -> None:
        super().__init__("player and team do not form a valid squad assignment")


class SquadLeadershipConflictError(ValueError):
    """A team already has a captain or wicket keeper for this match."""

    def __init__(self) -> None:
        super().__init__("team leadership role is already assigned for this match")


class DuplicateInningsError(ValueError):
    """An innings with this number already exists for the match."""

    def __init__(self) -> None:
        super().__init__("an innings with this number already exists for the match")


class DemoSeedConflictError(ValueError):
    """Existing data conflicts with the deterministic demo setup."""

    def __init__(self) -> None:
        super().__init__("existing data conflicts with the demo match setup")


class DuplicatePredictionError(ValueError):
    """Fan already submitted a prediction for this innings and over."""

    def __init__(self) -> None:
        super().__init__("you have already submitted a prediction for this over")


class ChatModerationBlockedError(ValueError):
    """Incoming chat message was rejected by AI content moderation."""

    def __init__(self, reason: str = "message violates community guidelines") -> None:
        self.reason = reason
        super().__init__(reason)


class RateLimitExceededError(Exception):
    """User exceeded the Redis-enforced request rate limit."""

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        super().__init__("rate limit exceeded; please slow down")


class ServiceUnavailableError(RuntimeError):
    """Mandatory downstream dependency (Redis or AI provider) is unavailable."""

    def __init__(self, message: str = "service temporarily unavailable") -> None:
        super().__init__(message)





