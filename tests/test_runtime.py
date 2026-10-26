"""Application lifecycle, readiness and configuration checks."""

import asyncio
from urllib.parse import urlsplit

import pytest

from main import app, lifespan
from shared.config.db import create_database_engine
from shared.config.settings import AppSettings, DatabaseSettings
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
            assert "/filings" in schema["paths"]
            assert "ExceptionResponse" in schema["components"]["schemas"]
            assert "ExceptionDetail" in schema["components"]["schemas"]
            assert "ErrorResponse" not in schema["components"]["schemas"]
        assert app.state.db_engine is None
        assert (
            await request(app, b"", content_type="", method="GET", path="/health/db")
        ).status == 503

    asyncio.run(scenario())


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
