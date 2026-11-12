"""Run Alembic migrations against the configured database or as offline SQL."""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from shared.config.db import create_database_engine
from shared.config.settings import DatabaseSettings
from shared.models import api_key, financial_report  # noqa: F401  registers the tables
from shared.models.base import Base


def run_offline() -> None:
    """Write the migration SQL without connecting, as `db/schema.sql` is generated."""
    context.configure(
        dialect_name="postgresql",
        target_metadata=Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_with_connection(connection: Connection) -> None:
    """Apply pending migrations on one open connection."""
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    """Apply pending migrations to the database named by `DatabaseSettings`."""
    engine = await create_database_engine(DatabaseSettings(db_pool_min_size=0))
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_with_connection)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
