"""Application lifecycle, readiness and configuration checks."""

import asyncio
from urllib.parse import urlsplit

import pytest

from main import app, lifespan
from shared.config.db import create_database_engine
from shared.config.settings import (
    AppSettings,
    DatabaseSettings,
    get_app_settings,
    get_database_settings,
    get_upload_settings,
)
from shared.middleware.upload_body_limit import UploadBodyLimitMiddleware
from tests.test_ingest import request


def test_application_lifespan_health_and_pool_closure() -> None:
    async def scenario() -> None:
        async with lifespan(app):
            assert (
                await request(app, b"", content_type="", method="GET", path="/health")
            ).status == 200
            assert (
                await request(
                    app, b"", content_type="", method="GET", path="/health/db"
                )
            ).status == 200
            schema = app.openapi()
            assert "/v1/filings" in schema["paths"]
            assert "/filings" not in schema["paths"]
            assert "ExceptionResponse" in schema["components"]["schemas"]
            assert "ExceptionDetail" in schema["components"]["schemas"]
            assert "ErrorResponse" not in schema["components"]["schemas"]
        assert app.state.db_engine is None
        assert (
            await request(app, b"", content_type="", method="GET", path="/health/db")
        ).status == 503

    asyncio.run(scenario())


def test_upload_limit_guards_the_versioned_filings_route() -> None:
    limiter = next(m for m in app.user_middleware if m.cls is UploadBodyLimitMiddleware)
    # The limiter path is a plain string; it must name the real upload route.
    path = limiter.kwargs["path"]
    assert path == "/v1/filings"
    assert "post" in app.openapi()["paths"][path]


def test_settings_getters_read_the_environment_once() -> None:
    assert get_app_settings() is get_app_settings()
    assert get_database_settings() is get_database_settings()
    assert get_upload_settings() is get_upload_settings()


def test_settings_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://placeholder/placeholder")
    assert DatabaseSettings().database_dsn == "postgresql://placeholder/placeholder"

    components = DatabaseSettings(
        database_url=None,
        postgres_user="test user",
        postgres_password="test:@password",
    )
    assert urlsplit(components.database_dsn).username == "test%20user"
    assert "test%3A%40password" in components.database_dsn

    for name, value in (
        ("DB_POOL_MIN_SIZE", "-1"),
        ("DB_POOL_MAX_SIZE", "0"),
        ("DB_CONNECT_TIMEOUT_SECONDS", "0"),
        ("DB_POOL_MIN_SIZE", "6"),
    ):
        with monkeypatch.context() as context:
            context.setenv(name, value)
            with pytest.raises(ValueError):
                DatabaseSettings()

    monkeypatch.setenv("APP_ENV", "PROD")
    assert AppSettings().app_env == "PROD"
    monkeypatch.setenv("APP_ENV", "invalid")
    with pytest.raises(ValueError):
        AppSettings()


def test_database_engine_uses_asyncpg_without_connecting() -> None:
    async def scenario() -> None:
        engine = await create_database_engine(
            DatabaseSettings(
                database_url="postgresql://user:pass@127.0.0.1/db", db_pool_min_size=0
            )
        )
        try:
            assert engine.dialect.is_async
            assert engine.url.drivername == "postgresql+asyncpg"
            assert engine.pool.size() == 5
        finally:
            await engine.dispose()

    asyncio.run(scenario())
