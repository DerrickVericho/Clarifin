"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import cast

import asyncpg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from extraction.archive import UploadLimits
from extraction.router import UploadBodyLimitMiddleware, router
from shared.config.db import DatabaseSettings, create_connection_pool


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    """Create and close the PostgreSQL pool with the FastAPI application."""
    settings = DatabaseSettings.from_environment()
    limits = UploadLimits.from_environment()
    pool = await create_connection_pool(settings)
    application.state.db_pool = pool
    application.state.upload_limits = limits
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(title="Clarifin", version="0.1.0", lifespan=lifespan)
app.add_middleware(UploadBodyLimitMiddleware)
app.include_router(router)


@app.get("/health")
async def health() -> dict[str, str]:
    """Report that the API process is running."""
    return {"status": "ok"}


@app.get("/health/db")
async def database_health(request: Request) -> JSONResponse:
    """Check PostgreSQL readiness with a minimal query."""
    pool = cast(asyncpg.Pool, request.app.state.db_pool)
    try:
        async with pool.acquire() as connection:
            await connection.execute("SELECT 1")
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ok"})
