"""The single place the application reads the environment and the `.env` file."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from pydantic import NonNegativeInt, PositiveFloat, PositiveInt, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class _EnvSettings(BaseSettings):
    """Shared `.env` loading for every settings group; declares no fields."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )


class AppSettings(_EnvSettings):
    """Application-wide runtime settings."""

    app_env: Literal["DEV", "PROD"] = "DEV"


class DatabaseSettings(_EnvSettings):
    """PostgreSQL connection and pool settings."""

    database_url: str | None = None
    postgres_user: str = "clarifin"
    postgres_password: str = "clarifin"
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
            return self.database_url

        user = quote(self.postgres_user, safe="")
        password = quote(self.postgres_password, safe="")
        database = quote(self.postgres_db, safe="")

        return (
            f"postgresql://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{database}"
        )


class UploadSettings(_EnvSettings):
    """Resource ceilings applied before and during ZIP extraction."""

    upload_max_bytes: PositiveInt = 25 * 1024 * 1024
    upload_max_uncompressed_bytes: PositiveInt = 200 * 1024 * 1024
    upload_max_file_bytes: PositiveInt = 25 * 1024 * 1024
    upload_max_files: PositiveInt = 200


@lru_cache
def get_app_settings() -> AppSettings:
    """Read application settings once per process."""
    return AppSettings()


@lru_cache
def get_database_settings() -> DatabaseSettings:
    """Read database settings once per process."""
    return DatabaseSettings()


@lru_cache
def get_upload_settings() -> UploadSettings:
    """Read upload limits once per process."""
    return UploadSettings()
