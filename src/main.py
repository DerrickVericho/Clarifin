"""FastAPI application entry point."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from extraction.errors import EXTRACTION_ERROR_STATUSES
from extraction.middleware import UploadBodyLimitMiddleware
from extraction.router import router
from extraction.validation import UploadLimits
from shared.config.db import DatabaseSettings, create_database_engine
from shared.exceptions.exception_handlers import configure_exception_handlers
from shared.logging import configure_logging
from shared.middleware.logging_middleware import RequestLogMiddleware


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
    """Create and dispose the async database engine with the application."""
    configure_logging(os.environ.get("APP_ENV", "DEV"))
    settings = DatabaseSettings.from_environment()
    limits = UploadLimits.from_environment()
    engine = await create_database_engine(settings)
    application.state.db_engine = engine
    application.state.db_sessions = async_sessionmaker(engine, expire_on_commit=False)
    application.state.upload_limits = limits
    try:
        yield
    finally:
        application.state.db_sessions = None
        application.state.db_engine = None
        await engine.dispose()


app = FastAPI(title="Clarifin", version="0.1.0", lifespan=lifespan)
configure_exception_handlers(app, error_statuses=EXTRACTION_ERROR_STATUSES)
app.add_middleware(UploadBodyLimitMiddleware)
app.add_middleware(RequestLogMiddleware)
app.include_router(router)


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
