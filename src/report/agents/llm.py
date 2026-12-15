"""Route a call to the local vLLM server or Gemini and run a LangChain tool loop."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

import httpx2
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from openai import APIError
from pydantic import BaseModel, SecretStr, ValidationError

from report.errors import LLMUnavailableException
from shared.config.llm import LLMSettings

LLMProvider = Literal["vllm", "gemini"]


def create_llm_client(
    provider: LLMProvider,
    settings: LLMSettings,
    http_client: httpx2.AsyncClient | None = None,
) -> ChatOpenAI:
    """Create a chat model for the provider the caller chose for this task."""
    timeout: float | httpx2.Timeout
    max_retries: int | None

    if provider == "vllm":
        vllm = settings.vllm
        base_url = str(vllm.vllm_base_url)
        api_key = vllm.vllm_api_key
        model = vllm.vllm_model
        timeout = httpx2.Timeout(
            vllm.vllm_timeout_seconds, connect=vllm.vllm_connect_timeout_seconds
        )
        max_retries = vllm.vllm_max_retries
    else:
        gemini = settings.gemini
        if gemini.gemini_api_key is None:
            raise LLMUnavailableException("Gemini is not configured")
        base_url = str(gemini.gemini_base_url)
        api_key = gemini.gemini_api_key
        model = gemini.gemini_model
        timeout = gemini.gemini_timeout_seconds
        max_retries = None

    return ChatOpenAI(
        model_name=model,
        openai_api_base=base_url,
        openai_api_key=SecretStr(api_key.get_secret_value()),
        request_timeout=timeout,
        max_retries=max_retries,
        http_async_client=http_client,
    )


async def complete_with_tools[M: BaseModel](
    llm: ChatOpenAI,
    messages: Sequence[BaseMessage],
    tools: Sequence[BaseTool],
    response_model: type[M],
    max_rounds: int,
) -> M:
    """Let the model call tools for up to `max_rounds`, then parse its final JSON answer."""
    try:
        return await _complete(llm, list(messages), tools, response_model, max_rounds)
    except (APIError, ValidationError, OutputParserException) as error:
        raise LLMUnavailableException() from error


async def _complete[M: BaseModel](
    llm: ChatOpenAI,
    messages: list[BaseMessage],
    tools: Sequence[BaseTool],
    response_model: type[M],
    max_rounds: int,
) -> M:
    """Run the tool rounds and the final structured call without translating errors."""
    by_name = {tool.name: tool for tool in tools}
    chat = llm.bind_tools(tools) if tools else llm

    for _ in range(max_rounds):
        reply = await chat.ainvoke(messages)
        if not isinstance(reply, AIMessage) or not reply.tool_calls:
            break

        messages.append(reply)
        for call in reply.tool_calls:
            tool = by_name.get(call["name"])
            result = (
                await tool.ainvoke(call)
                if tool
                else ToolMessage(
                    f"error: unknown tool {call['name']}", tool_call_id=call["id"] or ""
                )
            )
            messages.append(result)
    else:
        raise LLMUnavailableException("The language model kept calling tools")

    structured = llm.with_structured_output(response_model, method="json_schema")
    answer = await structured.ainvoke(messages)
    if not isinstance(answer, response_model):
        raise LLMUnavailableException("The language model answered in the wrong shape")

    return answer
