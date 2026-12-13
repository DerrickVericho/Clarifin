"""Settings for the language-model providers a call can choose between."""

from pydantic import BaseModel, Field, HttpUrl, PositiveFloat, SecretStr
from pydantic_settings import SettingsConfigDict

from shared.config.env import EnvSettings


class VLLMSettings(EnvSettings):
    """The local vLLM server's OpenAI-compatible endpoint and the model alias it serves."""

    # Compose passes an unset variable through as "", which must fall back to the default.
    model_config = SettingsConfigDict(env_ignore_empty=True)

    vllm_base_url: HttpUrl = HttpUrl("http://127.0.0.1:8000/v1")
    vllm_model: str = "chat"
    vllm_api_key: SecretStr = SecretStr("EMPTY")
    vllm_timeout_seconds: PositiveFloat = 60.0


class GeminiSettings(EnvSettings):
    """Google Gemini's OpenAI-compatible endpoint; no key means Gemini is not configured."""

    model_config = SettingsConfigDict(env_ignore_empty=True)

    gemini_base_url: HttpUrl = HttpUrl(
        "https://generativelanguage.googleapis.com/v1beta/openai/"
    )
    gemini_model: str = "gemini-3.8-flash"
    gemini_api_key: SecretStr | None = None
    gemini_timeout_seconds: PositiveFloat = 60.0


class LLMSettings(BaseModel):
    """Every provider's settings in one group, so a caller passes one object."""

    vllm: VLLMSettings = Field(default_factory=VLLMSettings)
    gemini: GeminiSettings = Field(default_factory=GeminiSettings)
