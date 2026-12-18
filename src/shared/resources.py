"""Runtime resources the application lifespan opens and request handlers read."""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from shared.config.llm import LLMSettings
from shared.config.settings import (
    AuthSettings,
    RedisSettings,
    UploadSettings,
    WebSearchSettings,
)
from shared.telemetry.tracing import Tracing

# A hung Redis must fail a cookie request quickly instead of stalling it.
REDIS_TIMEOUT_SECONDS = 2.0


@dataclass(frozen=True)
class AppResources:
    """The database, Redis, LLM tracing and the per-request settings of a running app."""

    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    upload_limits: UploadSettings
    redis: Redis
    auth: AuthSettings
    llm: LLMSettings = field(default_factory=LLMSettings)
    tracing: Tracing | None = None
    websearch: WebSearchSettings = field(default_factory=WebSearchSettings)


def create_redis_client(settings: RedisSettings) -> Redis:
    """Create a Redis client that connects lazily, on its first command."""
    return Redis.from_url(
        settings.redis_url.get_secret_value(),
        decode_responses=True,
        socket_timeout=REDIS_TIMEOUT_SECONDS,
        socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
    )


def get_resources(request: Request) -> AppResources | None:
    """Return the resources the lifespan opened, or nothing outside its lifetime."""
    resources = getattr(request.app.state, "resources", None)
    return resources if isinstance(resources, AppResources) else None
