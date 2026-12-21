"""Alembic migration environment for Krikbuzz Live.

Configuration rules:
- ``target_metadata`` is the shared model Base metadata; importing
  ``app.models`` registers all ten approved tables before Alembic reads it.
- The database URL comes from the application configuration
  (``app.core.config.get_settings().effective_database_url()``); nothing is
  hardcoded and no credential is ever printed.
- ``KRIKBUZZ_MIGRATION_DATABASE_URL`` overrides the URL. It exists for
  offline SQL generation against a dummy URL and for migration integration
  tests that target a dedicated test database instead of the developer's
  normal database.
- Online migrations use a migration-scoped engine with NullPool: migrations
  need exactly one short-lived connection, and pooling them adds no value.
  This is deliberately not a second application engine configuration; the
  application engine in ``app.db.database`` remains the only runtime engine.
- Offline mode emits SQL without a database connection, which suits the
  PostgreSQL-only dialect used by the approved schema (generated columns,
  deferred constraints, functional/partial indexes, constraint triggers).
"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.models import Base  # noqa: F401  (imports register all ten models)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def _resolve_url() -> str:
    override = os.environ.get("KRIKBUZZ_MIGRATION_DATABASE_URL")
    return override or get_settings().effective_database_url()


target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a live database connection."""
    context.configure(
        url=_resolve_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against the resolved database URL."""
    engine = create_engine(_resolve_url(), poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
