"""Where settings load from: the committed `config.env`, then the local `.env`, at the repository root."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Anchored to the repository root so the working directory never decides whether it loads.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
CONFIG_FILE = ENV_FILE.parent / "config.env"


class EnvSettings(BaseSettings):
    """Shared file loading for every settings group: `.env` overrides `config.env`; declares no fields."""

    model_config = SettingsConfigDict(
        env_file=(CONFIG_FILE, ENV_FILE), env_file_encoding="utf-8", extra="ignore"
    )
