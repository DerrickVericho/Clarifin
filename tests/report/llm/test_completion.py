"""The fallback loop and the OpenAI-compatible tool loop, against a fake server."""

import asyncio
import json
import logging
from collections.abc import Callable

import httpx2
import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from pydantic import SecretStr

from report.errors import LLMUnavailableException
from report.llm.client import create_llm_clients
from report.llm.completion import complete_with_fallback
from report.schemas import RequestIntent, SearchIssuersArgs
from shared.config.llm import (
    GeminiSettings,
    LLMProvider,
    LLMSettings,
    VLLMSettings,
)
from shared.telemetry.tracing import Tracing
from tests.shared.telemetry.test_tracing import (
    attribute,
    finished,
    metadata,
    tracing_with,
)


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
    replies = [completion({"content": '{"status":"not_a_report"}'})] * 2
    settings = LLMSettings(
        vllm=VLLMSettings(vllm_model="local"),
        gemini=GeminiSettings(gemini_api_key=SecretStr("k"), gemini_model="g"),
    )

    for provider in ("vllm", "gemini"):
        clients = create_llm_clients(
            provider, settings, fake_server(replies, bodies, urls)
        )
        asyncio.run(complete_with_fallback(clients, USER, [], RequestIntent, 1))

    assert urls[0].startswith("http://127.0.0.1:8000/v1/")
    assert urls[1].startswith(
        "https://generativelanguage.googleapis.com/v1beta/openai/"
    )
    assert [body["model"] for body in bodies] == ["local", "g"]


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
    clients = create_llm_clients("vllm", LLMSettings(), http)

    intent = asyncio.run(
        complete_with_fallback(clients, USER, [ECHO], RequestIntent, 3)
    )

    assert calls == ["x"]
    assert intent == RequestIntent(status="not_a_report")
    assert bodies[-1]["response_format"]["type"] == "json_schema"  # type: ignore[index]
    assert "tools" not in bodies[-1]


def test_exceeding_tool_rounds_is_unavailable() -> None:
    http = fake_server([tool_call("echo", '{"query":"x"}')] * 3, [], [])
    clients = create_llm_clients("vllm", LLMSettings(), http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_fallback(clients, USER, [ECHO], RequestIntent, 2))


def test_without_tools_only_the_structured_call_is_made() -> None:
    bodies: list[dict[str, object]] = []
    http = fake_server(
        [completion({"content": '{"status":"not_a_report"}'})], bodies, []
    )
    clients = create_llm_clients("vllm", LLMSettings(), http)

    intent = asyncio.run(complete_with_fallback(clients, USER, [], RequestIntent, 1))

    assert intent == RequestIntent(status="not_a_report")
    assert len(bodies) == 1
    assert bodies[0]["response_format"]["type"] == "json_schema"  # type: ignore[index]


def test_invalid_final_json_is_unavailable() -> None:
    http = fake_server([completion({"content": "not json"})], [], [])
    clients = create_llm_clients("vllm", LLMSettings(), http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_fallback(clients, USER, [], RequestIntent, 1))


@pytest.mark.parametrize(
    ("message", "finish_reason"),
    [
        pytest.param({"content": '{"status":'}, "length", id="cut off"),
        pytest.param({"content": ""}, "content_filter", id="filtered"),
        pytest.param({"content": None, "refusal": "no"}, "stop", id="refused"),
        pytest.param({"content": ""}, "stop", id="empty"),
    ],
)
def test_unfinished_answer_is_unavailable(
    message: dict[str, object], finish_reason: str
) -> None:
    body = completion(message).json()
    body["choices"][0]["finish_reason"] = finish_reason
    http = fake_server([httpx2.Response(200, json=body)], [], [])
    clients = create_llm_clients("vllm", LLMSettings(), http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_fallback(clients, USER, [], RequestIntent, 1))


def test_server_error_is_unavailable() -> None:
    http = httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(500))
    )
    clients = create_llm_clients("vllm", LLMSettings(), http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_fallback(clients, USER, [], RequestIntent, 1))


def test_vllm_retries_then_gives_up() -> None:
    attempts: list[str] = []

    def refuse(request: httpx2.Request) -> httpx2.Response:
        attempts.append(str(request.url))
        return httpx2.Response(503)

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(refuse))
    settings = LLMSettings(vllm=VLLMSettings(vllm_max_retries=1))
    clients = create_llm_clients("vllm", settings, http)

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_fallback(clients, USER, [], RequestIntent, 1))

    assert len(attempts) == 2


USER_AND_SYSTEM = [SystemMessage("s"), HumanMessage("x")]
AUTO = LLMSettings(
    vllm=VLLMSettings(vllm_max_retries=0),
    gemini=GeminiSettings(gemini_api_key=SecretStr("k")),
)
ANSWER = completion({"content": '{"status":"not_a_report"}'})


def two_providers(
    vllm: Callable[[httpx2.Request], httpx2.Response],
    gemini: list[httpx2.Response],
    gemini_bodies: list[dict[str, object]],
) -> httpx2.AsyncClient:
    gemini_queue = iter(gemini)

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "generativelanguage.googleapis.com":
            gemini_bodies.append(json.loads(request.content))
            return next(gemini_queue)
        return vllm(request)

    return httpx2.AsyncClient(transport=httpx2.MockTransport(respond))


def refuse(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("refused", request=request)


def run_fallback(
    choice: LLMProvider, settings: LLMSettings, http: httpx2.AsyncClient
) -> RequestIntent:
    clients = create_llm_clients(choice, settings, http)
    return asyncio.run(
        complete_with_fallback(clients, USER_AND_SYSTEM, [ECHO], RequestIntent, 3)
    )


def test_auto_falls_back_when_vllm_refuses(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="report.llm")
    http = two_providers(refuse, [completion({"content": "ok"}), ANSWER], [])

    intent = run_fallback("auto", AUTO, http)

    assert intent == RequestIntent(status="not_a_report")
    fallback = [r for r in caplog.records if r.getMessage() == "llm_fallback"]
    assert len(fallback) == 1
    assert fallback[0].levelno == logging.WARNING
    assert fallback[0].__dict__["provider"] == "vllm"
    assert fallback[0].__dict__["next_provider"] == "gemini"
    assert fallback[0].__dict__["error_type"] == "APIConnectionError"
    answered = [r for r in caplog.records if r.getMessage() == "llm_answered"]
    assert len(answered) == 1
    assert answered[0].levelno == logging.INFO
    assert answered[0].__dict__["provider"] == "gemini"


def test_auto_falls_back_on_read_timeout(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="report.llm")

    def stall(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    http = two_providers(stall, [completion({"content": "ok"}), ANSWER], [])

    run_fallback("auto", AUTO, http)

    fallback = [r for r in caplog.records if r.getMessage() == "llm_fallback"]
    assert fallback[0].__dict__["error_type"] == "APITimeoutError"


def test_auto_falls_back_on_server_error() -> None:
    http = two_providers(
        lambda _: httpx2.Response(503), [completion({"content": "ok"}), ANSWER], []
    )

    assert run_fallback("auto", AUTO, http) == RequestIntent(status="not_a_report")


def test_gemini_restarts_from_original_messages() -> None:
    calls.clear()
    bodies: list[dict[str, object]] = []
    vllm = iter([tool_call("echo", '{"query":"x"}')])

    def answer_then_refuse(request: httpx2.Request) -> httpx2.Response:
        try:
            return next(vllm)
        except StopIteration:
            return refuse(request)

    http = two_providers(
        answer_then_refuse, [completion({"content": "ok"}), ANSWER], bodies
    )

    run_fallback("auto", AUTO, http)

    assert calls == ["x"]
    assert bodies[0]["messages"] == [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "x"},
    ]


def test_unusable_vllm_answer_does_not_fall_back() -> None:
    bodies: list[dict[str, object]] = []
    vllm = iter([completion({"content": "ok"}), completion({"content": "not json"})])
    http = two_providers(lambda _: next(vllm), [], bodies)

    with pytest.raises(LLMUnavailableException):
        run_fallback("auto", AUTO, http)

    assert bodies == []


def test_vllm_client_error_does_not_fall_back() -> None:
    bodies: list[dict[str, object]] = []
    http = two_providers(lambda _: httpx2.Response(401), [], bodies)

    with pytest.raises(LLMUnavailableException):
        run_fallback("auto", AUTO, http)

    assert bodies == []


def test_auto_without_gemini_key_is_unavailable() -> None:
    settings = LLMSettings(vllm=VLLMSettings(vllm_max_retries=0))
    http = two_providers(refuse, [], [])

    with pytest.raises(LLMUnavailableException):
        run_fallback("auto", settings, http)


def test_no_configured_provider_is_unavailable_when_asked() -> None:
    clients = create_llm_clients("gemini", LLMSettings())

    with pytest.raises(LLMUnavailableException):
        asyncio.run(complete_with_fallback(clients, USER, [], RequestIntent, 1))


def test_both_providers_down_is_unavailable() -> None:
    http = two_providers(refuse, [httpx2.Response(503)] * 3, [])

    with pytest.raises(LLMUnavailableException):
        run_fallback("auto", AUTO, http)


def test_single_provider_choice_calls_only_that_provider() -> None:
    bodies: list[dict[str, object]] = []
    vllm_hosts: list[str] = []

    def vllm_answers(request: httpx2.Request) -> httpx2.Response:
        vllm_hosts.append(request.url.host)
        return ANSWER

    run_fallback("vllm", AUTO, two_providers(vllm_answers, [], bodies))
    assert bodies == []

    vllm_hosts.clear()
    run_fallback("gemini", AUTO, two_providers(vllm_answers, [ANSWER, ANSWER], bodies))
    assert vllm_hosts == []
    assert len(bodies) == 2


def traced_run(
    tracing: Tracing,
    choice: LLMProvider,
    settings: LLMSettings,
    http: httpx2.AsyncClient,
) -> RequestIntent:
    clients = create_llm_clients(choice, settings, http)
    return asyncio.run(
        complete_with_fallback(
            clients, USER_AND_SYSTEM, [ECHO], RequestIntent, 3, tracing=tracing
        )
    )


def observation_type(span: ReadableSpan) -> object:
    return attribute(span, "type")


def test_one_attempt_holds_the_model_and_tool_calls() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)
    http = fake_server(
        [tool_call("echo", '{"query":"x"}'), completion({"content": "done"}), ANSWER],
        [],
        [],
    )

    traced_run(tracing, "vllm", LLMSettings(), http)

    spans = finished(tracing, exporter)
    (attempt,) = [span for span in spans if span.name == "llm-attempt"]
    assert metadata(attempt, "provider") == "vllm"
    assert metadata(attempt, "model") == "chat"
    assert [observation_type(span) for span in spans].count("generation") == 3
    assert any(
        span.name == "echo" and observation_type(span) == "tool" for span in spans
    )
    assert attempt.context is not None
    assert {span.context.trace_id for span in spans if span.context} == {
        attempt.context.trace_id
    }


def test_fallback_shows_a_failed_then_a_successful_attempt() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)
    http = two_providers(refuse, [completion({"content": "ok"}), ANSWER], [])

    traced_run(tracing, "auto", AUTO, http)

    attempts = [s for s in finished(tracing, exporter) if s.name == "llm-attempt"]
    assert [metadata(a, "provider") for a in attempts] == ["vllm", "gemini"]
    assert attribute(attempts[0], "level") == "ERROR"
    # LangChain may raise its own subclass of the OpenAI error, so only the family is pinned.
    assert "ConnectionError" in str(attribute(attempts[0], "status_message"))
    assert attribute(attempts[1], "level") != "ERROR"


def test_two_clients_in_one_process_each_get_their_own_spans() -> None:
    exporters = (InMemorySpanExporter(), InMemorySpanExporter())
    tracings = [tracing_with(exporter) for exporter in exporters]

    for tracing in tracings:
        traced_run(tracing, "vllm", LLMSettings(), fake_server([ANSWER] * 2, [], []))

    for tracing, exporter in zip(tracings, exporters, strict=True):
        spans = finished(tracing, exporter)
        assert [span.name for span in spans].count("llm-attempt") == 1
        assert [observation_type(span) for span in spans].count("generation") == 2
