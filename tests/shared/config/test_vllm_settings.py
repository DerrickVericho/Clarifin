"""vLLM settings read from the environment."""

import pytest

from shared.config.llm import VLLMSettings
from shared.config.settings import Settings


def test_vllm_settings_default_to_local_server_and_chat_alias() -> None:
    settings = VLLMSettings()

    assert str(settings.vllm_base_url) == "http://127.0.0.1:8000/v1"
    assert settings.vllm_model == "chat"
    assert settings.vllm_api_key.get_secret_value() == "EMPTY"


def test_vllm_settings_read_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLLM_BASE_URL", "http://vllm:8000/v1")
    monkeypatch.setenv("VLLM_MODEL", "other")

    settings = VLLMSettings()

    assert str(settings.vllm_base_url) == "http://vllm:8000/v1"
    assert settings.vllm_model == "other"


def test_empty_model_falls_back_to_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLLM_MODEL", "")

    assert VLLMSettings().vllm_model == "chat"


def test_settings_carry_vllm_group() -> None:
    assert isinstance(Settings().llm.vllm, VLLMSettings)
