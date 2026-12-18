"""Build the chat models for the local vLLM server and Gemini, in the order to try them."""

from __future__ import annotations

from dataclasses import dataclass

import httpx2
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from report.errors import LLMUnavailableException
from shared.config.llm import LLMProvider, LLMSettings


@dataclass(frozen=True)
class ProviderClient:
    """A chat model together with the provider it talks to."""

    provider: LLMProvider
    llm: ChatOpenAI


def create_llm_clients(
    provider: LLMProvider,
    settings: LLMSettings,
    http_client: httpx2.AsyncClient | None = None,
) -> list[ProviderClient]:
    """Create the chat models to try in order; `auto` adds Gemini only when it has a key."""
    clients: list[ProviderClient] = []

    if provider in ("vllm", "auto"):
        clients.append(ProviderClient("vllm", _vllm_client(settings, http_client)))

    if provider == "gemini" or (
        provider == "auto" and settings.gemini.gemini_api_key is not None
    ):
        clients.append(ProviderClient("gemini", _gemini_client(settings, http_client)))

    return clients


def _vllm_client(
    settings: LLMSettings, http_client: httpx2.AsyncClient | None
) -> ChatOpenAI:
    """Build the chat model for the local vLLM server with short connect timeout and retries."""
    vllm = settings.vllm

    return ChatOpenAI(
        model_name=vllm.vllm_model,
        openai_api_base=str(vllm.vllm_base_url),
        openai_api_key=SecretStr(vllm.vllm_api_key.get_secret_value()),
        request_timeout=httpx2.Timeout(
            vllm.vllm_timeout_seconds, connect=vllm.vllm_connect_timeout_seconds
        ),
        max_retries=vllm.vllm_max_retries,
        http_async_client=http_client,
    )


def _gemini_client(
    settings: LLMSettings, http_client: httpx2.AsyncClient | None
) -> ChatOpenAI:
    """Build the chat model for Gemini, failing when no key is configured."""
    gemini = settings.gemini
    if gemini.gemini_api_key is None:
        raise LLMUnavailableException("Gemini is not configured")

    return ChatOpenAI(
        model_name=gemini.gemini_model,
        openai_api_base=str(gemini.gemini_base_url),
        openai_api_key=SecretStr(gemini.gemini_api_key.get_secret_value()),
        request_timeout=gemini.gemini_timeout_seconds,
        http_async_client=http_client,
    )
