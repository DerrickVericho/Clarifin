"""The single place the application reads the environment and the `.env` file."""

from __future__ import annotations

import secrets
import tomllib
from functools import lru_cache
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import (
    BaseModel,
    DirectoryPath,
    Field,
    HttpUrl,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    model_validator,
)
from pydantic_settings import SettingsConfigDict

from shared.config.db import DatabaseSettings
from shared.config.env import ENV_FILE, EnvSettings
from shared.config.llm import LLMSettings

PYPROJECT = ENV_FILE.parent / "pyproject.toml"

# No default password is allowed to PROD
DEFAULT_DATABASE_PASSWORDS = frozenset({"clarifin", "postgres"})
DEFAULT_REDIS_PASSWORDS = frozenset({"clarifin", ""})


def _project_version() -> str:
    """Read the release version declared in `pyproject.toml`."""
    with PYPROJECT.open("rb") as file:
        return str(tomllib.load(file)["project"]["version"])


class AppSettings(EnvSettings):
    """Application-wide runtime settings."""

    app_env: Literal["DEV", "PROD"] = "DEV"
    app_version: str = Field(default_factory=_project_version)


class RedisSettings(EnvSettings):
    """Redis connection that holds which browser sessions are active."""

    redis_url: SecretStr = SecretStr("redis://:clarifin@127.0.0.1:6379/0")


class AuthSettings(EnvSettings):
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


class UploadSettings(EnvSettings):
    """Resource ceilings applied before and during ZIP extraction."""

    upload_max_bytes: PositiveInt = 25 * 1024 * 1024
    upload_max_uncompressed_bytes: PositiveInt = 200 * 1024 * 1024
    upload_max_file_bytes: PositiveInt = 25 * 1024 * 1024
    upload_max_files: PositiveInt = 200


class IngestSettings(EnvSettings):
    """The folder watcher's server address, API key and folder; not part of `Settings`."""

    # An empty INGEST_WATCH_DIR must fail, not read as the working directory.
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    ingest_api_url: HttpUrl = HttpUrl("http://127.0.0.1:8080/api")
    ingest_api_key: SecretStr = Field(min_length=1)
    ingest_watch_dir: DirectoryPath
    ingest_poll_seconds: PositiveInt = 5


class TelemetrySettings(EnvSettings):
    """Where metrics are exported; no endpoint means no export."""

    # Compose passes an unset variable through as "", which must mean "not configured".
    model_config = SettingsConfigDict(env_ignore_empty=True)

    otel_exporter_otlp_endpoint: str | None = None


class LangfuseSettings(EnvSettings):
    """Where LLM traces go; no keys means no tracing."""

    # Compose passes an unset variable through as "", which must mean "not configured".
    model_config = SettingsConfigDict(env_ignore_empty=True)

    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: HttpUrl = HttpUrl("https://cloud.langfuse.com")

    @model_validator(mode="after")
    def _reject_one_key_without_the_other(self) -> LangfuseSettings:
        """Refuse a half-configured key pair instead of silently tracing nothing."""
        if (self.langfuse_public_key is None) != (self.langfuse_secret_key is None):
            raise ValueError(
                "Set both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY, or neither"
            )
        return self


class WebSearchSettings(EnvSettings):
    """The Tavily search API; no key means web search is not configured."""

    # Compose passes an unset variable through as "", which must mean "not configured".
    model_config = SettingsConfigDict(env_ignore_empty=True)

    tavily_api_key: SecretStr | None = None
    tavily_base_url: HttpUrl = HttpUrl("https://api.tavily.com")
    tavily_timeout_seconds: PositiveFloat = 20.0


class Settings(BaseModel):
    """Every settings group, read together and validated across groups."""

    app: AppSettings = Field(default_factory=AppSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    upload: UploadSettings = Field(default_factory=UploadSettings)
    telemetry: TelemetrySettings = Field(default_factory=TelemetrySettings)
    langfuse: LangfuseSettings = Field(default_factory=LangfuseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    websearch: WebSearchSettings = Field(default_factory=WebSearchSettings)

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
