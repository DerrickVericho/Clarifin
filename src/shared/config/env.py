"""Where settings load from: the repository root's `.env`, shared by every settings group."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchored to the repository root so the working directory never decides whether it loads.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class EnvSettings(BaseSettings):
    """Shared `.env` loading for every settings group; declares no fields."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )
