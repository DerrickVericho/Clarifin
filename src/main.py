"""FastAPI application factory; run with `uvicorn main:create_app --factory`."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from opentelemetry.sdk.metrics import MeterProvider
from sqlalchemy.ext.asyncio import async_sessionmaker

from router import router
from shared.config.db import create_database_engine
from shared.config.settings import Settings, get_settings
from shared.exceptions.exception_handlers import configure_exception_handlers
from shared.middleware import configure_middleware
from shared.resources import AppResources, create_redis_client
from shared.telemetry.logging import configure_logging
from shared.telemetry.metrics import (
    create_meter_provider,
    instrument_app,
)
from shared.telemetry.tracing import Tracing, create_tracing
from shared.validation import validate_key


def create_app(
    settings: Settings | None = None,
    meter_provider: MeterProvider | None = None,
    tracing: Tracing | None = None,
) -> FastAPI:
    """Build the API around one settings snapshot, read from the environment by default."""
    config = settings or get_settings()
    meters = meter_provider or create_meter_provider(config, config.app.app_version)
    tracer = tracing or create_tracing(config.langfuse, config.app)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
        """Open the database resources for the application's lifetime, then flush telemetry."""
        configure_logging(config.app.app_env)
        engine = await create_database_engine(config.database)
        redis = create_redis_client(config.redis)
        validate_key(config)

        application.state.resources = AppResources(
            engine=engine,
            sessions=async_sessionmaker(engine, expire_on_commit=False),
            upload_limits=config.upload,
            redis=redis,
            auth=config.auth,
            llm=config.llm,
            tracing=tracer,
            websearch=config.websearch,
        )
        try:
            yield
        finally:
            application.state.resources = None
            await redis.aclose()
            await engine.dispose()
            meters.shutdown()
            if tracer is not None:
                tracer.client.shutdown()

    app = FastAPI(title="Clarifin", version=config.app.app_version, lifespan=lifespan)
    configure_exception_handlers(app)
    configure_middleware(app, config)
    app.include_router(router)
    instrument_app(app, meters)

    return app
