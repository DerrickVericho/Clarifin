"""The provider router and the OpenAI-compatible tool loop, against a fake server."""

import asyncio
import json

import httpx2
import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool
from pydantic import SecretStr

from report.agents.llm import complete_with_tools, create_llm_client
from report.errors import LLMUnavailableException
from report.schemas import RequestIntent, SearchIssuersArgs
from shared.config.llm import GeminiSettings, LLMSettings, VLLMSettings


def completion(message: dict[str, object]) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": "m",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", **message},
                }
            ],
        },
    )


def tool_call(name: str, arguments: str) -> httpx2.Response:
    return completion(
        {
            "content": None,
            "tool_calls": [
                {
                    "id": "t1",
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            ],
        }
    )


def fake_server(
    responses: list[httpx2.Response], bodies: list[dict[str, object]], urls: list[str]
) -> httpx2.AsyncClient:
    queue = iter(responses)

    def respond(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        urls.append(str(request.url))
        return next(queue)

    return httpx2.AsyncClient(transport=httpx2.MockTransport(respond))


async def echo(query: str) -> str:
    calls.append(query)
    return "[]"


calls: list[str] = []
ECHO = StructuredTool.from_function(
    coroutine=echo,
    name="echo",
    description="Echo the query.",
    args_schema=SearchIssuersArgs,
)
USER = [HumanMessage("x")]


def test_each_provider_uses_its_own_endpoint_and_model() -> None:
    bodies: list[dict[str, object]] = []
    urls: list[str] = []
    replies = [completion({"content": '{"status":"not_a_report"}'})] * 4
    settings = LLMSettings(
        vllm=VLLMSettings(vllm_model="local"),
        gemini=GeminiSettings(gemini_api_key=SecretStr("k"), gemini_model="g"),
    )

    for provider in ("vllm", "gemini"):
        llm = create_llm_client(provider, settings, fake_server(replies, bodies, urls))
        asyncio.run(complete_with_tools(llm, USER, [], RequestIntent, 1))

    assert urls[0].startswith("http://127.0.0.1:8000/v1/")
    assert urls[2].startswith(
        "https://generativelanguage.googleapis.com/v1beta/openai/"
    )
    assert [body["model"] for body in bodies] == ["local", "local", "g", "g"]


def test_gemini_without_key_is_unavailable() -> None:
    with pytest.raises(LLMUnavailableException):
        create_llm_client("gemini", LLMSettings())


def test_tool_call_then_final_answer() -> None:
    calls.clear()
    bodies: list[dict[str, object]] = []
    http = fake_server(
        [
            tool_call("echo", '{"query":"x"}'),
            completion({"content": "done"}),
            completion({"content": '{"status":"not_a_report"}'}),
        ],
        bodies,
        [],
    )
    llm = create_llm_client("vllm", LLMSettings(), http)

    intent = asyncio.run(complete_with_tools(llm, USER, [ECHO], RequestIntent, 3))

    assert calls == ["x"]
    assert intent == RequestIntent(status="not_a_report")
    assert bodies[-1]["response_format"]["type"] == "json_schema"  # type: ignore[index]
    assert "tools" not in bodies[-1]


def test_exceeding_tool_rounds_is_unavailable() -> None:
    http = fake_server([tool_call("echo", '{"query":"x"}')] * 3, [], [])
    llm = create_llm_client("vllm", LLMSettings(), http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_tools(llm, USER, [ECHO], RequestIntent, 2))


def test_invalid_final_json_is_unavailable() -> None:
    http = fake_server(
        [completion({"content": "ok"}), completion({"content": "not json"})], [], []
    )
    llm = create_llm_client("vllm", LLMSettings(), http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_tools(llm, USER, [], RequestIntent, 1))


def test_server_error_is_unavailable() -> None:
    http = httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(500))
    )
    llm = create_llm_client("vllm", LLMSettings(), http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_tools(llm, USER, [], RequestIntent, 1))


def test_vllm_client_uses_short_connect_timeout_and_retries() -> None:
    settings = LLMSettings(
        vllm=VLLMSettings(
            vllm_max_retries=1, vllm_connect_timeout_seconds=2, vllm_timeout_seconds=30
        )
    )

    llm = create_llm_client("vllm", settings)

    assert llm.max_retries == 1
    assert llm.request_timeout == httpx2.Timeout(30, connect=2)


def test_vllm_retries_then_gives_up() -> None:
    attempts: list[str] = []

    def refuse(request: httpx2.Request) -> httpx2.Response:
        attempts.append(str(request.url))
        return httpx2.Response(503)

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(refuse))
    settings = LLMSettings(vllm=VLLMSettings(vllm_max_retries=1))
    llm = create_llm_client("vllm", settings, http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_tools(llm, USER, [], RequestIntent, 1))

    assert len(attempts) == 2
