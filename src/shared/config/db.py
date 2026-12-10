"""Asynchronous SQLAlchemy engine construction."""

from __future__ import annotations

import socket
from contextlib import AsyncExitStack
from urllib.parse import quote

from pydantic import (
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    model_validator,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, InterfaceError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from shared.config.env import EnvSettings

# SQLSTATE classes for connection exception, insufficient resources and operator
# intervention. The asyncpg dialect raises these as plain DBAPIError, never as
# OperationalError, so the server's code is the only reliable signal.
UNAVAILABLE_SQLSTATE_PREFIXES = ("08", "53", "57P")

UNREACHABLE_ERRORS = (
    InterfaceError,
    PoolTimeoutError,
    ConnectionError,
    TimeoutError,
    socket.gaierror,
)


class DatabaseSettings(EnvSettings):
    """PostgreSQL connection and pool settings."""

    database_url: SecretStr | None = None
    postgres_user: str = "clarifin"
    postgres_password: SecretStr = SecretStr("clarifin")
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "clarifin"

    db_pool_min_size: NonNegativeInt = 0
    db_pool_max_size: PositiveInt = 5
    db_connect_timeout_seconds: PositiveFloat = 5.0

    @model_validator(mode="after")
    def _reject_inverted_pool_bounds(self) -> DatabaseSettings:
        """Reject a connection pool whose maximum is below its minimum."""
        if self.db_pool_max_size < self.db_pool_min_size:
            raise ValueError("DB_POOL_MAX_SIZE must be at least DB_POOL_MIN_SIZE")
        return self

    @property
    def database_dsn(self) -> str:
        """`DATABASE_URL` when set, else a DSN built from the `POSTGRES_*` variables."""
        if self.database_url:
            return self.database_url.get_secret_value()

        user = quote(self.postgres_user, safe="")
        password = quote(self.postgres_password.get_secret_value(), safe="")
        database = quote(self.postgres_db, safe="")

        return (
            f"postgresql://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{database}"
        )


async def create_database_engine(settings: DatabaseSettings) -> AsyncEngine:
    """Create an async engine and prewarm its configured minimum connections."""
    url = make_url(settings.database_dsn).set(drivername="postgresql+asyncpg")
    engine = create_async_engine(
        url,
        pool_size=settings.db_pool_max_size,
        max_overflow=0,
        pool_timeout=settings.db_connect_timeout_seconds,
        connect_args={"timeout": settings.db_connect_timeout_seconds},
    )

    try:
        async with AsyncExitStack() as stack:
            for _ in range(settings.db_pool_min_size):
                await stack.enter_async_context(engine.connect())
    except Exception:
        await engine.dispose()
        raise

    return engine


def is_database_unavailable(failure: Exception) -> bool:
    """Tell whether a failure means PostgreSQL is unreachable or refusing work."""
    if isinstance(failure, UNREACHABLE_ERRORS):
        return True

    if isinstance(failure, DBAPIError):
        sqlstate = getattr(failure.orig, "sqlstate", None)
        return isinstance(sqlstate, str) and sqlstate.startswith(
            UNAVAILABLE_SQLSTATE_PREFIXES
        )

    return False
