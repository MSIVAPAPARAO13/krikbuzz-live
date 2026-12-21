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

