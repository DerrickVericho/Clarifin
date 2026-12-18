"""Settings for the language-model providers a call can choose between."""

from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    NonNegativeInt,
    PositiveFloat,
    SecretStr,
)
from pydantic_settings import SettingsConfigDict

from shared.config.env import EnvSettings

LLMProvider = Literal["vllm", "gemini", "auto"]


class LLMRoutingSettings(EnvSettings):
    """Which provider answers each kind of call; `auto` asks vLLM, then falls back to Gemini."""

    llm_intent_provider: LLMProvider = "vllm"
    llm_context_provider: LLMProvider = "gemini"


class VLLMSettings(EnvSettings):
    """The local vLLM server's OpenAI-compatible endpoint and the model alias it serves."""

    # Compose passes an unset variable through as "", which must fall back to the default.
    model_config = SettingsConfigDict(env_ignore_empty=True)

    vllm_base_url: HttpUrl = HttpUrl("http://127.0.0.1:8000/v1")
    vllm_model: str = "chat"
    vllm_api_key: SecretStr = SecretStr("EMPTY")
    vllm_timeout_seconds: PositiveFloat = 30.0
    vllm_connect_timeout_seconds: PositiveFloat = 2.0
    vllm_max_retries: NonNegativeInt = 2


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

    routing: LLMRoutingSettings = Field(default_factory=LLMRoutingSettings)
    vllm: VLLMSettings = Field(default_factory=VLLMSettings)
    gemini: GeminiSettings = Field(default_factory=GeminiSettings)
