"""Alembic migrations, the ORM models and the generated schema.sql stay in step."""

import asyncio
from collections.abc import Callable
from io import StringIO
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.engine import Connection, make_url

from shared.config.db import create_database_engine
from shared.config.settings import DatabaseSettings
from shared.models import api_key, financial_report  # noqa: F401  registers the tables
from shared.models.base import Base

ROOT = Path(__file__).resolve().parents[1]
SCRATCH_DATABASE = "clarifin_migration_check"


def test_schema_sql_is_generated_from_migrations() -> None:
    buffer = StringIO()
    command.upgrade(
        Config(toml_file=ROOT / "pyproject.toml", output_buffer=buffer),
        "head",
        sql=True,
    )

    def normalize(script: str) -> list[str]:
        """Ignore line endings and trailing spaces that editors may rewrite."""
        return [line.rstrip() for line in script.strip().splitlines()]

    schema = (ROOT / "db/schema.sql").read_text(encoding="utf-8-sig")
    assert normalize(schema) == normalize(buffer.getvalue()), (
        "db/schema.sql is stale; regenerate it with "
        "`uv run alembic upgrade head --sql > db/schema.sql` (from Git Bash)"
    )


def test_migrations_build_the_mapped_schema_and_downgrade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = make_url(DatabaseSettings().database_dsn)
    admin_dsn = server.render_as_string(hide_password=False)

    async def admin(statement: str) -> None:
        """Run one statement outside a transaction on the configured server."""
        connection = await asyncpg.connect(admin_dsn)
        try:
            await connection.execute(statement)
        finally:
            await connection.close()

    def difference(connection: Connection) -> list[object]:
        """List what autogenerate would still change to match the models."""
        return list(
            compare_metadata(MigrationContext.configure(connection), Base.metadata)
        )

    def table_names(connection: Connection) -> set[str]:
        """List the tables left in the public schema."""
        return set(inspect(connection).get_table_names())

    async def inspect_scratch[T](probe: Callable[[Connection], T]) -> T:
        """Run one synchronous inspection against the scratch database."""
        engine = await create_database_engine(DatabaseSettings(db_pool_min_size=0))
        try:
            async with engine.connect() as connection:
                return await connection.run_sync(probe)
        finally:
            await engine.dispose()

    asyncio.run(admin(f"DROP DATABASE IF EXISTS {SCRATCH_DATABASE}"))
    asyncio.run(admin(f"CREATE DATABASE {SCRATCH_DATABASE}"))
    monkeypatch.setenv(
        "DATABASE_URL",
        server.set(database=SCRATCH_DATABASE).render_as_string(hide_password=False),
    )
    config = Config(toml_file=ROOT / "pyproject.toml")
    try:
        command.upgrade(config, "head")
        assert asyncio.run(inspect_scratch(difference)) == []

        command.downgrade(config, "base")
        assert asyncio.run(inspect_scratch(table_names)) == {"alembic_version"}
    finally:
        asyncio.run(admin(f"DROP DATABASE IF EXISTS {SCRATCH_DATABASE}"))
