"""Database settings and asynchronous SQLAlchemy engine construction."""

from __future__ import annotations

import os
from contextlib import AsyncExitStack
from dataclasses import dataclass
from urllib.parse import quote

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    """Configuration required to connect to PostgreSQL."""

    dsn: str
    min_size: int = 0
    max_size: int = 5
    timeout_seconds: float = 5.0

    @classmethod
    def from_environment(cls) -> DatabaseSettings:
        """Build database settings from `DATABASE_URL` or PostgreSQL variables."""
        dsn = os.environ.get("DATABASE_URL") or _dsn_from_components()
        settings = cls(
            dsn=dsn,
            min_size=_non_negative_int("DB_POOL_MIN_SIZE", 0),
            max_size=_positive_int("DB_POOL_MAX_SIZE", 5),
            timeout_seconds=_positive_float("DB_CONNECT_TIMEOUT_SECONDS", 5.0),
        )
        if settings.max_size < settings.min_size:
            raise ValueError(
                "DB_POOL_MAX_SIZE must be greater than or equal to DB_POOL_MIN_SIZE"
            )
        return settings


async def create_database_engine(settings: DatabaseSettings) -> AsyncEngine:
    """Create an async engine and prewarm its configured minimum connections."""
    url = make_url(settings.dsn).set(drivername="postgresql+asyncpg")
    engine = create_async_engine(
        url,
        pool_size=settings.max_size,
        max_overflow=0,
        pool_timeout=settings.timeout_seconds,
        connect_args={"timeout": settings.timeout_seconds},
    )
    try:
        async with AsyncExitStack() as stack:
            for _ in range(settings.min_size):
                await stack.enter_async_context(engine.connect())
    except Exception:
        await engine.dispose()
        raise
    return engine


def _dsn_from_components() -> str:
    """Build a local PostgreSQL DSN from component environment variables."""
    user = quote(os.environ.get("POSTGRES_USER", "clarifin"), safe="")
    password = quote(os.environ.get("POSTGRES_PASSWORD", "clarifin"), safe="")
    host = os.environ.get("POSTGRES_HOST", "127.0.0.1")
    port = os.environ.get("POSTGRES_PORT", "5432")
    database = quote(os.environ.get("POSTGRES_DB", "clarifin"), safe="")
    return f"postgresql://{user}:{password}@{host}:{port}/{database}"


def _non_negative_int(name: str, default: int) -> int:
    """Read a non-negative integer environment setting."""
    value = int(os.environ.get(name, str(default)))
    if value < 0:
        raise ValueError(f"{name} must not be negative")
    return value


def _positive_int(name: str, default: int) -> int:
    """Read a positive integer environment setting."""
    value = _non_negative_int(name, default)
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


def _positive_float(name: str, default: float) -> float:
    """Read a positive floating-point environment setting."""
    value = float(os.environ.get(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value
