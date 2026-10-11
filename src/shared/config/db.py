"""Database settings and FastAPI connection-pool construction."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import quote

import asyncpg


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    """Configuration required to connect to PostgreSQL."""

    dsn: str
    min_size: int = 0
    max_size: int = 5
    timeout_seconds: float = 5.0

    @classmethod
    def from_environment(cls) -> DatabaseSettings:
        """Build database settings from `DATABASE_URL` or PostgreSQL variables.

        Returns:
            DatabaseSettings: Validated connection-pool configuration.

        Raises:
            ValueError: If pool sizes or timeout are invalid.
        """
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


async def create_connection_pool(settings: DatabaseSettings) -> asyncpg.Pool:
    """Create and initialize an asynchronous PostgreSQL pool.

    Args:
        settings: PostgreSQL connection and pool settings.

    Returns:
        asyncpg.Pool: An initialized pool that the caller must close.
    """
    return await asyncpg.create_pool(
        dsn=settings.dsn,
        min_size=settings.min_size,
        max_size=settings.max_size,
        timeout=settings.timeout_seconds,
    )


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
