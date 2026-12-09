"""The single place the application reads the environment and the `.env` file."""

from __future__ import annotations

import secrets
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote, urlsplit

from pydantic import (
    BaseModel,
    DirectoryPath,
    Field,
    HttpUrl,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchored to the repository root so the working directory never decides whether it loads.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
PYPROJECT = ENV_FILE.parent / "pyproject.toml"

# No default password is allowed to PROD
DEFAULT_DATABASE_PASSWORDS = frozenset({"clarifin", "postgres"})
DEFAULT_REDIS_PASSWORDS = frozenset({"clarifin", ""})


def _project_version() -> str:
    """Read the release version declared in `pyproject.toml`."""
    with PYPROJECT.open("rb") as file:
        return str(tomllib.load(file)["project"]["version"])


class _EnvSettings(BaseSettings):
    """Shared `.env` loading for every settings group; declares no fields."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )


class AppSettings(_EnvSettings):
    """Application-wide runtime settings."""

    app_env: Literal["DEV", "PROD"] = "DEV"
    app_version: str = Field(default_factory=_project_version)


class DatabaseSettings(_EnvSettings):
    """PostgreSQL connection and pool settings."""

    database_url: SecretStr | None = None
    postgres_user: str = "clarifin"
    postgres_password: SecretStr = SecretStr("clarifin")
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "clarifin"

    db_pool_min_size: NonNegativeInt = 0
    db_pool_max_size: PositiveInt = 5
    db_connect_timeout_seconds: PositiveFloat = 5.0

    @model_validator(mode="after")
    def _reject_inverted_pool_bounds(self) -> DatabaseSettings:
        """Reject a connection pool whose maximum is below its minimum."""
        if self.db_pool_max_size < self.db_pool_min_size:
            raise ValueError("DB_POOL_MAX_SIZE must be at least DB_POOL_MIN_SIZE")
        return self

    @property
    def database_dsn(self) -> str:
        """`DATABASE_URL` when set, else a DSN built from the `POSTGRES_*` variables."""
        if self.database_url:
            return self.database_url.get_secret_value()

        user = quote(self.postgres_user, safe="")
        password = quote(self.postgres_password.get_secret_value(), safe="")
        database = quote(self.postgres_db, safe="")

        return (
            f"postgresql://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{database}"
        )


class RedisSettings(_EnvSettings):
    """Redis connection that holds which browser sessions are active."""

    redis_url: SecretStr = SecretStr("redis://:clarifin@127.0.0.1:6379/0")


class AuthSettings(_EnvSettings):
    """Google sign-in and the browser session cookie it starts."""

    # Compose passes an unset variable through as "", which must mean "not configured".
    model_config = SettingsConfigDict(env_ignore_empty=True)

    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    # Signs the short-lived OAuth state cookie. Unset means a random key per process, which
    # only breaks a login caught mid-flight by a restart; set it to run several workers.
    oauth_state_secret: SecretStr = Field(
        default_factory=lambda: SecretStr(secrets.token_urlsafe(32))
    )

    session_ttl_hours: PositiveInt = 168
    session_cookie_secure: bool = True

    @property
    def app_origin(self) -> str | None:
        """The browser origin the API is served from, taken from the redirect URI."""
        if not self.google_redirect_uri:
            return None

        parts = urlsplit(self.google_redirect_uri)
        return f"{parts.scheme}://{parts.netloc}"


class UploadSettings(_EnvSettings):
    """Resource ceilings applied before and during ZIP extraction."""

    upload_max_bytes: PositiveInt = 25 * 1024 * 1024
    upload_max_uncompressed_bytes: PositiveInt = 200 * 1024 * 1024
    upload_max_file_bytes: PositiveInt = 25 * 1024 * 1024
    upload_max_files: PositiveInt = 200


class IngestSettings(_EnvSettings):
    """The folder watcher's server address, API key and folder; not part of `Settings`."""

    # An empty INGEST_WATCH_DIR must fail, not read as the working directory.
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    ingest_api_url: HttpUrl = HttpUrl("http://127.0.0.1:8080/api")
    ingest_api_key: SecretStr = Field(min_length=1)
    ingest_watch_dir: DirectoryPath
    ingest_poll_seconds: PositiveInt = 5


class TelemetrySettings(_EnvSettings):
    """Where metrics are exported; no endpoint means no export."""

    # Compose passes an unset variable through as "", which must mean "not configured".
    model_config = SettingsConfigDict(env_ignore_empty=True)

    otel_exporter_otlp_endpoint: str | None = None


class VLLMSettings(_EnvSettings):
    """The local vLLM server's OpenAI-compatible endpoint and the model alias it serves."""

    # Compose passes an unset variable through as "", which must fall back to the default.
    model_config = SettingsConfigDict(env_ignore_empty=True)

    vllm_base_url: HttpUrl = HttpUrl("http://127.0.0.1:8000/v1")
    vllm_model: str = "chat"
    vllm_api_key: SecretStr = SecretStr("EMPTY")
    vllm_timeout_seconds: PositiveFloat = 60.0


class Settings(BaseModel):
    """Every settings group, read together and validated across groups."""

    app: AppSettings = Field(default_factory=AppSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    upload: UploadSettings = Field(default_factory=UploadSettings)
    telemetry: TelemetrySettings = Field(default_factory=TelemetrySettings)
    vllm: VLLMSettings = Field(default_factory=VLLMSettings)

    @model_validator(mode="after")
    def _reject_default_password_in_prod(self) -> Settings:
        """Refuse to run in PROD against a database or Redis with a well-known password."""
        if self.app.app_env != "PROD":
            return self

        database_password = _url_password(self.database.database_dsn)
        if database_password in DEFAULT_DATABASE_PASSWORDS:
            raise ValueError(
                "APP_ENV=PROD requires a non-default POSTGRES_PASSWORD or DATABASE_URL"
            )

        redis_password = _url_password(self.redis.redis_url.get_secret_value())
        if redis_password in DEFAULT_REDIS_PASSWORDS:
            raise ValueError(
                "APP_ENV=PROD requires a non-default password in REDIS_URL"
            )

        return self


def _url_password(url: str) -> str:
    """Return the decoded password of a connection URL, or "" when it has none."""
    return unquote(urlsplit(url).password or "")


@lru_cache
def get_settings() -> Settings:
    """Read every settings group once per process."""
    return Settings()
