"""Shared declarative base and naming conventions for all ORM models.

The metadata naming convention guarantees deterministic constraint names so
future Alembic autogenerate diffs stay stable. Table-level constraint names
that need to be human-readable (composite uniques, check constraints,
composite foreign keys) are still passed explicitly in each model.
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0N_name)s",
    "uq": "uq_%(table_name)s_%(column_0N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base shared by every Krikbuzz Live model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
