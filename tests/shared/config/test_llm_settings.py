"""Provider choice and vLLM retry settings read from the environment."""

import pytest
from pydantic import ValidationError

from shared.config.llm import LLMRoutingSettings, LLMSettings, VLLMSettings


def test_intent_provider_defaults_to_vllm() -> None:
    assert LLMRoutingSettings().llm_intent_provider == "vllm"


def test_intent_provider_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_INTENT_PROVIDER", "auto")

    assert LLMRoutingSettings().llm_intent_provider == "auto"


@pytest.mark.parametrize("value", ["Auto", "all", ""])
def test_intent_provider_rejects_other_values(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("LLM_INTENT_PROVIDER", value)

    with pytest.raises(ValidationError, match="llm_intent_provider"):
        LLMRoutingSettings()


def test_context_provider_defaults_to_gemini() -> None:
    assert LLMRoutingSettings().llm_context_provider == "gemini"


def test_llm_settings_carry_routing_group() -> None:
    assert isinstance(LLMSettings().routing, LLMRoutingSettings)


def test_vllm_retry_and_timeout_defaults() -> None:
    settings = VLLMSettings()

    assert settings.vllm_max_retries == 2
    assert settings.vllm_connect_timeout_seconds == 2.0
    assert settings.vllm_timeout_seconds == 30.0
