"""The committed `config.env`: loaded before `.env`, naming only real, non-secret settings."""

from shared.config.db import DatabaseSettings
from shared.config.env import CONFIG_FILE, ENV_FILE, EnvSettings
from shared.config.llm import GeminiSettings, LLMRoutingSettings, VLLMSettings
from shared.config.settings import (
    AppSettings,
    AuthSettings,
    IngestSettings,
    LangfuseSettings,
    RedisSettings,
    TelemetrySettings,
    UploadSettings,
    WebSearchSettings,
)

GROUPS = (
    AppSettings,
    DatabaseSettings,
    RedisSettings,
    AuthSettings,
    UploadSettings,
    WebSearchSettings,
    IngestSettings,
    TelemetrySettings,
    LangfuseSettings,
    VLLMSettings,
    GeminiSettings,
    LLMRoutingSettings,
)


def config_keys() -> list[str]:
    """Read the variable names set in `config.env`."""
    lines = CONFIG_FILE.read_text(encoding="utf-8").splitlines()
    return [
        line.split("=", 1)[0]
        for line in lines
        if line.strip() and not line.startswith("#")
    ]


def test_env_file_wins_over_config_file() -> None:
    assert EnvSettings.model_config["env_file"] == (CONFIG_FILE, ENV_FILE)


def test_config_file_keys_name_real_settings() -> None:
    fields = {name.upper() for group in GROUPS for name in group.model_fields}

    assert config_keys()
    assert set(config_keys()) <= fields


def secret_keys() -> set[str]:
    """Name every variable whose field holds a `SecretStr`."""
    return {
        name.upper()
        for group in GROUPS
        for name, field in group.model_fields.items()
        if "SecretStr" in str(field.annotation)
    }


def test_secret_fields_are_recognised() -> None:
    assert {"DATABASE_URL", "REDIS_URL", "GEMINI_API_KEY"} <= secret_keys()


def test_config_file_holds_no_secret() -> None:
    assert not set(config_keys()) & secret_keys()
