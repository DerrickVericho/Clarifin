"""Application lifecycle, readiness and configuration checks."""

import asyncio
import json
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from pydantic import SecretStr, ValidationError

from main import create_app
from shared.config.db import create_database_engine
from shared.config.settings import (
    ENV_FILE,
    PYPROJECT,
    AppSettings,
    DatabaseSettings,
    IngestSettings,
    RedisSettings,
    Settings,
    TelemetrySettings,
    WebSearchSettings,
    get_settings,
)
from shared.middleware.upload_body_limit import UploadBodyLimitMiddleware
from tests.extraction.test_ingest import request

# Non-default credentials, so a PROD check fails only on the setting under test.
SAFE_DATABASE = DatabaseSettings(database_url="postgresql://user:n0t@127.0.0.1/db")
SAFE_REDIS = RedisSettings(redis_url=SecretStr("redis://:n0t-default@127.0.0.1:6379/0"))


def test_application_lifespan_health_and_pool_closure() -> None:
    app = create_app()

    async def scenario() -> None:
        async with app.router.lifespan_context(app):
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
        assert app.state.resources is None
        assert (
            await request(app, b"", content_type="", method="GET", path="/health/db")
        ).status == 503

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("key", "levels"),
    [(None, ["WARNING"]), (SecretStr("tvly-secret"), [])],
)
def test_start_warns_once_when_web_search_has_no_key(
    capsys: pytest.CaptureFixture[str], key: SecretStr | None, levels: list[str]
) -> None:
    websearch = WebSearchSettings(tavily_api_key=key)
    app = create_app(Settings(websearch=websearch))

    async def scenario() -> None:
        async with app.router.lifespan_context(app):
            assert app.state.resources.websearch is websearch

    asyncio.run(scenario())

    # Starting the app replaces the root log handlers, so read its JSON lines from stdout.
    output = capsys.readouterr().out
    records = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    assert [
        record["level"]
        for record in records
        if record["event"] == "web_search_not_configured"
    ] == levels
    assert "tvly-secret" not in output


def test_upload_limit_guards_the_versioned_filings_route() -> None:
    app = create_app()
    limiter = next(m for m in app.user_middleware if m.cls is UploadBodyLimitMiddleware)
    # The limiter path is a plain string; it must name the real upload route.
    path = limiter.kwargs["path"]
    assert path == "/v1/filings"
    assert "post" in app.openapi()["paths"][path]


def test_settings_getter_reads_the_environment_once() -> None:
    assert get_settings() is get_settings()


def test_env_file_does_not_depend_on_the_working_directory() -> None:
    assert ENV_FILE == Path(__file__).resolve().parents[1] / ".env"


def test_database_secrets_stay_out_of_repr() -> None:
    settings = DatabaseSettings(
        database_url="postgresql://user:s3cret@127.0.0.1/db",
        postgres_password="s3cret",
    )
    assert "s3cret" not in repr(settings)
    assert "s3cret" not in str(settings)
    assert "s3cret" not in repr(Settings(database=settings))
    assert settings.database_dsn == "postgresql://user:s3cret@127.0.0.1/db"


@pytest.mark.parametrize(
    "database",
    [
        {"database_url": None, "postgres_password": "clarifin"},
        {"database_url": None, "postgres_password": "postgres"},
        {"database_url": "postgresql://user:clarifin@127.0.0.1/db"},
    ],
)
def test_prod_refuses_default_database_password(
    database: dict[str, str | None],
) -> None:
    with pytest.raises(ValueError, match="POSTGRES_PASSWORD"):
        Settings(
            app=AppSettings(app_env="PROD"),
            database=DatabaseSettings(**database),
            redis=SAFE_REDIS,
        )

    assert Settings(
        app=AppSettings(app_env="DEV"), database=DatabaseSettings(**database)
    )


def test_prod_accepts_a_non_default_database_password() -> None:
    assert Settings(
        app=AppSettings(app_env="PROD"),
        database=DatabaseSettings(database_url=None, postgres_password="n0t-default"),
        redis=SAFE_REDIS,
    )
    assert Settings(
        app=AppSettings(app_env="PROD"),
        database=DatabaseSettings(database_url="postgresql://user:n0t@127.0.0.1/db"),
        redis=SAFE_REDIS,
    )


@pytest.mark.parametrize(
    "redis_url",
    ["redis://:clarifin@127.0.0.1:6379/0", "redis://127.0.0.1:6379/0"],
)
def test_prod_refuses_default_or_missing_redis_password(redis_url: str) -> None:
    redis = RedisSettings(redis_url=SecretStr(redis_url))

    with pytest.raises(ValueError, match="REDIS_URL"):
        Settings(app=AppSettings(app_env="PROD"), database=SAFE_DATABASE, redis=redis)

    assert Settings(app=AppSettings(app_env="DEV"), database=SAFE_DATABASE, redis=redis)
    assert Settings(
        app=AppSettings(app_env="PROD"), database=SAFE_DATABASE, redis=SAFE_REDIS
    )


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
    monkeypatch.delenv("APP_ENV")

    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    assert AppSettings().app_version == project["version"]
    monkeypatch.setenv("APP_VERSION", "0.1.0+abc1234")
    assert AppSettings().app_version == "0.1.0+abc1234"

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    assert TelemetrySettings().otel_exporter_otlp_endpoint == "http://collector:4318"
    # Compose passes an unset variable through as an empty string.
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    assert TelemetrySettings().otel_exporter_otlp_endpoint is None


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


def test_ingest_settings_refuse_an_empty_folder_without_leaking_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse an empty INGEST_WATCH_DIR and keep the key out of the error."""
    monkeypatch.setenv("INGEST_API_KEY", "s3cret-key")
    monkeypatch.setenv("INGEST_WATCH_DIR", "")

    with pytest.raises(ValidationError) as failure:
        IngestSettings()

    assert "ingest_watch_dir" in str(failure.value)
    assert "s3cret-key" not in str(failure.value)


def test_ingest_settings_refuse_an_empty_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Refuse an empty INGEST_API_KEY."""
    monkeypatch.setenv("INGEST_API_KEY", "")
    monkeypatch.setenv("INGEST_WATCH_DIR", str(tmp_path))

    with pytest.raises(ValidationError) as failure:
        IngestSettings()

    assert "ingest_api_key" in str(failure.value)


def test_ingest_settings_defaults_and_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Default the URL and poll interval, and hide the key from repr."""
    monkeypatch.setenv("INGEST_API_KEY", "s3cret-key")
    monkeypatch.setenv("INGEST_WATCH_DIR", str(tmp_path))

    settings = IngestSettings()

    assert str(settings.ingest_api_url) == "http://127.0.0.1:8080/api"
    assert settings.ingest_poll_seconds == 5
    assert "s3cret-key" not in repr(settings)
