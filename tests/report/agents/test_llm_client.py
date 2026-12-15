"""Which chat models each provider setting builds, and how they are configured."""

import httpx2
import pytest
from pydantic import SecretStr

from report.agents.llm_client import create_llm_clients
from report.errors import LLMUnavailableException
from shared.config.llm import (
    GeminiSettings,
    LLMProvider,
    LLMSettings,
    VLLMSettings,
)

AUTO = LLMSettings(
    vllm=VLLMSettings(vllm_max_retries=0),
    gemini=GeminiSettings(gemini_api_key=SecretStr("k")),
)


@pytest.mark.parametrize(
    ("choice", "providers"),
    [("vllm", ["vllm"]), ("gemini", ["gemini"]), ("auto", ["vllm", "gemini"])],
)
def test_create_llm_clients_order(choice: LLMProvider, providers: list[str]) -> None:
    assert [c.provider for c in create_llm_clients(choice, AUTO)] == providers


def test_auto_without_gemini_key_has_only_vllm() -> None:
    assert [c.provider for c in create_llm_clients("auto", LLMSettings())] == ["vllm"]


def test_gemini_without_key_is_unavailable() -> None:
    with pytest.raises(LLMUnavailableException):
        create_llm_clients("gemini", LLMSettings())


def test_vllm_client_uses_short_connect_timeout_and_retries() -> None:
    settings = LLMSettings(
        vllm=VLLMSettings(
            vllm_max_retries=1, vllm_connect_timeout_seconds=2, vllm_timeout_seconds=30
        )
    )

    llm = create_llm_clients("vllm", settings)[0].llm

    assert llm.max_retries == 1
    assert llm.request_timeout == httpx2.Timeout(30, connect=2)
