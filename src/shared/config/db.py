"""Asynchronous SQLAlchemy engine construction."""

from __future__ import annotations

import socket
from contextlib import AsyncExitStack

from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, InterfaceError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from shared.config.settings import DatabaseSettings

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
