"""Runtime resources the application lifespan opens and request handlers read."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from shared.config.settings import UploadSettings


@dataclass(frozen=True)
class AppResources:
    """The database engine, its session factory and the upload limits of a running app."""

    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    upload_limits: UploadSettings


def get_resources(request: Request) -> AppResources | None:
    """Return the resources the lifespan opened, or nothing outside its lifetime."""
    resources = getattr(request.app.state, "resources", None)
    return resources if isinstance(resources, AppResources) else None
