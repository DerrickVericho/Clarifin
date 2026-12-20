"""Ask each provider in turn for a structured answer, letting it call tools first if it has any."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import LangChainException
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIError, InternalServerError, OpenAIError
from pydantic import BaseModel

from report.errors import LLMUnavailableException
from report.llm.client import ProviderClient
from shared.telemetry.tracing import Tracing, langchain_callbacks, span

logger = logging.getLogger(__name__)


async def complete_with_fallback[M: BaseModel](
    clients: Sequence[ProviderClient],
    messages: Sequence[BaseMessage],
    tools: Sequence[BaseTool],
    response_model: type[M],
    max_rounds: int,
    *,
    tracing: Tracing | None = None,
) -> M:
    """Try each client in order from the original messages, moving on only when one is unreachable."""
    callbacks = langchain_callbacks(tracing)

    for index, client in enumerate(clients):
        attempt = {"provider": client.provider, "model": client.llm.model_name}
        try:
            with span(tracing, "llm-attempt", metadata=attempt):
                answer = await _complete(
                    client.llm,
                    list(messages),
                    tools,
                    response_model,
                    max_rounds,
                    callbacks,
                )
        except (APIConnectionError, InternalServerError) as error:
            if index + 1 == len(clients):
                raise LLMUnavailableException() from error

            logger.warning(
                "llm_fallback",
                extra={
                    "provider": client.provider,
                    "next_provider": clients[index + 1].provider,
                    "error_type": _openai_error_name(error),
                },
            )
        # Cut-off, filtered, refused, empty and malformed answers, besides rejected requests.
        except (OpenAIError, LangChainException, ValueError) as error:
            raise LLMUnavailableException() from error
        else:
            logger.info("llm_answered", extra={"provider": client.provider})
            return answer

    raise LLMUnavailableException("No language model is configured")


def _openai_error_name(error: APIError) -> str:
    """Name the OpenAI exception class behind an error, skipping LangChain's subclasses."""
    return next(
        cls.__name__
        for cls in type(error).__mro__
        if cls.__module__.startswith("openai")
    )


async def _complete[M: BaseModel](
    llm: ChatOpenAI,
    messages: list[BaseMessage],
    tools: Sequence[BaseTool],
    response_model: type[M],
    max_rounds: int,
    callbacks: Sequence[BaseCallbackHandler],
) -> M:
    """Run the tool rounds, if any, and the structured call without translating errors."""
    config: RunnableConfig = {"callbacks": list(callbacks)}

    if tools:
        await _run_tool_rounds(llm, messages, tools, max_rounds, config)

    structured = llm.with_structured_output(response_model, method="json_schema")
    answer = await structured.ainvoke(messages, config)
    if not isinstance(answer, response_model):
        raise LLMUnavailableException("The language model answered in the wrong shape")

    return answer


async def _run_tool_rounds(
    llm: ChatOpenAI,
    messages: list[BaseMessage],
    tools: Sequence[BaseTool],
    max_rounds: int,
    config: RunnableConfig,
) -> None:
    """Let the model call tools until it stops, adding each call and result to the messages."""
    by_name = {tool.name: tool for tool in tools}
    chat = llm.bind_tools(tools)

    for _ in range(max_rounds):
        reply = await chat.ainvoke(messages, config)
        if not isinstance(reply, AIMessage) or not reply.tool_calls:
            return

        messages.append(reply)
        for call in reply.tool_calls:
            tool = by_name.get(call["name"])
            result = (
                await tool.ainvoke(call, config)
                if tool
                else ToolMessage(
                    f"error: unknown tool {call['name']}", tool_call_id=call["id"] or ""
                )
            )
            messages.append(result)

    raise LLMUnavailableException("The language model kept calling tools")
