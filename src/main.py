"""FastAPI application factory; run with `uvicorn main:create_app --factory`."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from opentelemetry.sdk.metrics import MeterProvider
from sqlalchemy.ext.asyncio import async_sessionmaker

from extraction.router import router as extraction_router
from shared.config.db import create_database_engine
from shared.config.settings import Settings, get_settings
from shared.exceptions.exception_handlers import configure_exception_handlers
from shared.health import router as health_router
from shared.middleware.logging_middleware import RequestLogMiddleware
from shared.middleware.upload_body_limit import (
    MULTIPART_OVERHEAD_BYTES,
    UploadBodyLimitMiddleware,
)
from shared.resources import AppResources
from shared.telemetry.logging import configure_logging
from shared.telemetry.metrics import (
    create_meter_provider,
    instrument_app,
)


def create_app(
    settings: Settings | None = None, meter_provider: MeterProvider | None = None
) -> FastAPI:
    """Build the API around one settings snapshot, read from the environment by default."""
    config = settings or get_settings()
    meters = meter_provider or create_meter_provider(config, config.app.app_version)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
        """Open the database resources for the application's lifetime."""
        configure_logging(config.app.app_env)
        engine = await create_database_engine(config.database)

        application.state.resources = AppResources(
            engine=engine,
            sessions=async_sessionmaker(engine, expire_on_commit=False),
            upload_limits=config.upload,
        )
        try:
            yield
        finally:
            application.state.resources = None
            await engine.dispose()
            meters.shutdown()

    app = FastAPI(title="Clarifin", version=config.app.app_version, lifespan=lifespan)
    configure_exception_handlers(app)
    app.add_middleware(
        UploadBodyLimitMiddleware,
        path="/v1/filings",
        max_bytes=config.upload.upload_max_bytes + MULTIPART_OVERHEAD_BYTES,
    )
    app.add_middleware(RequestLogMiddleware)
    app.include_router(health_router)
    app.include_router(extraction_router, prefix="/v1")
    instrument_app(app, meters)

    return app
