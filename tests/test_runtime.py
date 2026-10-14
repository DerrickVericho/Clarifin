"""Application lifecycle, readiness and configuration checks."""

import asyncio
from urllib.parse import urlsplit

import pytest

from main import app, lifespan
from shared.config.db import DatabaseSettings, create_database_engine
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


def test_database_environment_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_USER", "test user")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test:@password")
    settings = DatabaseSettings.from_environment()
    assert urlsplit(settings.dsn).username == "test%20user"
    assert "test%3A%40password" in settings.dsn
    monkeypatch.setenv("DATABASE_URL", "postgresql://placeholder/placeholder")
    assert (
        DatabaseSettings.from_environment().dsn
        == "postgresql://placeholder/placeholder"
    )
    for name, value in (
        ("DB_POOL_MIN_SIZE", "-1"),
        ("DB_POOL_MAX_SIZE", "0"),
        ("DB_CONNECT_TIMEOUT_SECONDS", "0"),
        ("DB_POOL_MIN_SIZE", "6"),
    ):
        with monkeypatch.context() as context:
            context.setenv(name, value)
            with pytest.raises(ValueError):
                DatabaseSettings.from_environment()


def test_database_engine_uses_asyncpg_without_connecting() -> None:
    async def scenario() -> None:
        engine = await create_database_engine(
            DatabaseSettings(dsn="postgresql://user:pass@127.0.0.1/db")
        )
        try:
            assert engine.dialect.is_async
            assert engine.url.drivername == "postgresql+asyncpg"
            assert engine.pool.size() == 5
        finally:
            await engine.dispose()

    asyncio.run(scenario())
