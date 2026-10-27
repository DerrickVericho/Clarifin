"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from extraction.router import FILINGS_PATH, router
from shared.config.db import create_database_engine
from shared.config.settings import (
    get_app_settings,
    get_database_settings,
    get_upload_settings,
)
from shared.exceptions.exception_handlers import configure_exception_handlers
from shared.logging import configure_logging
from shared.middleware.logging_middleware import RequestLogMiddleware
from shared.middleware.upload_body_limit import (
    MULTIPART_OVERHEAD_BYTES,
    UploadBodyLimitMiddleware,
)

API_PREFIX = "/v1"


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    """Create and dispose the async database engine with the application."""
    configure_logging(get_app_settings().app_env)
    limits = get_upload_settings()
    engine = await create_database_engine(get_database_settings())
    application.state.db_engine = engine
    application.state.db_sessions = async_sessionmaker(engine, expire_on_commit=False)
    application.state.upload_limits = limits
    application.state.upload_body_max_bytes = (
        limits.upload_max_bytes + MULTIPART_OVERHEAD_BYTES
    )
    try:
        yield
    finally:
        application.state.db_sessions = None
        application.state.db_engine = None
        await engine.dispose()


app = FastAPI(title="Clarifin", version="0.1.0", lifespan=lifespan)
configure_exception_handlers(app)
app.add_middleware(UploadBodyLimitMiddleware, path=f"{API_PREFIX}{FILINGS_PATH}")
app.add_middleware(RequestLogMiddleware)
app.include_router(router, prefix=API_PREFIX)


@app.get("/health")
async def health() -> dict[str, str]:
    """Report that the API process is running."""
    return {"status": "ok"}


@app.get("/health/db")
async def database_health(request: Request) -> JSONResponse:
    """Check PostgreSQL readiness with a minimal query."""
    engine = cast(AsyncEngine | None, request.app.state.db_engine)
    if engine is None:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ok"})
