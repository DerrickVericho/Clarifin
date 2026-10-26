"""Asynchronous SQLAlchemy engine construction."""

from __future__ import annotations

from contextlib import AsyncExitStack

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from shared.config.settings import DatabaseSettings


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
