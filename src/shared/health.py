"""Unversioned liveness and readiness endpoints for container health checks."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from shared.resources import get_resources

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    """Report that the API process is running."""
    return {"status": "ok"}


@router.get("/health/db")
async def database_health(request: Request) -> JSONResponse:
    """Check PostgreSQL readiness with a minimal query."""
    resources = get_resources(request)
    if resources is None:
        return JSONResponse(status_code=503, content={"status": "unavailable"})

    try:
        async with resources.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unavailable"})

    return JSONResponse(status_code=200, content={"status": "ok"})
