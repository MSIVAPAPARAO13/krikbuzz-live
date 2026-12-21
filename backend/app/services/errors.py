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
