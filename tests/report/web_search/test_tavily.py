"""Tavily requests and failures, through the real SDK on a fake transport."""

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import SecretStr
from tavily.errors import (
    BadRequestError,
    ForbiddenError,
    InvalidAPIKeyError,
    UsageLimitExceededError,
)

from report.web_search.errors import WebSearchUnavailableException
from report.web_search.records import WebTopic
from report.web_search.schemas import WebResult
from report.web_search.tavily import tavily_search
from shared.config.settings import WebSearchSettings

KEY = SecretStr("tvly-test")
ANSWER = {
    "query": "q",
    "results": [
        {"title": "t", "url": "https://news.example/a", "content": "c", "score": 0.9}
    ],
}


def search(
    handler: Callable[[httpx.Request], httpx.Response],
    topic: WebTopic = "news",
    settings: WebSearchSettings | None = None,
) -> list[WebResult]:
    """Run one search against a fake Tavily, with a key unless the settings say otherwise."""
    configured = settings or WebSearchSettings(tavily_api_key=KEY)

    async def scenario() -> list[WebResult]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await tavily_search(configured, http)(topic, "a query")

    return asyncio.run(scenario())


@pytest.mark.parametrize(
    ("topic", "expected"),
    [
        ("profile", {"topic": "general", "country": "indonesia"}),
        ("risks", {"topic": "general", "country": "indonesia"}),
        ("news", {"topic": "news", "time_range": "year"}),
    ],
)
def test_request_carries_key_and_topic_parameters(
    topic: WebTopic, expected: dict[str, str]
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=ANSWER)

    results = search(handler, topic)

    (request,) = requests
    assert str(request.url) == "https://api.tavily.com/search"
    assert request.headers["authorization"] == "Bearer tvly-test"
    assert "x-tavily-access-mode" not in request.headers
    assert json.loads(request.content) == {
        "query": "a query",
        "search_depth": "advanced",
        "max_results": 5,
        "chunks_per_source": 3,
        "include_raw_content": False,
        **expected,
    }
    assert results == [WebResult(title="t", url="https://news.example/a", content="c")]


def test_request_uses_the_configured_timeout() -> None:
    timeouts: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json=ANSWER)

    search(
        handler,
        settings=WebSearchSettings(tavily_api_key=KEY, tavily_timeout_seconds=7.0),
    )

    assert timeouts == [7.0]


@pytest.mark.parametrize(
    ("status", "cause"),
    [
        (400, BadRequestError),
        (401, InvalidAPIKeyError),
        (403, ForbiddenError),
        (429, UsageLimitExceededError),
        (432, ForbiddenError),
        (433, ForbiddenError),
        (500, httpx.HTTPStatusError),
    ],
)
def test_error_status_is_unavailable(status: int, cause: type[Exception]) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": {"error": "vendor detail"}})

    with pytest.raises(WebSearchUnavailableException) as failure:
        search(handler)

    assert isinstance(failure.value.__cause__, cause)
    assert "vendor detail" not in str(failure.value)


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectError])
def test_unreachable_tavily_is_unavailable(
    failure: type[httpx.TransportError],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure("down", request=request)

    with pytest.raises(WebSearchUnavailableException):
        search(handler)


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b'{"results": null}', b'{"results": [{"title": "t"}]}'],
)
def test_unusable_answer_is_unavailable(body: bytes) -> None:
    with pytest.raises(WebSearchUnavailableException):
        search(lambda _: httpx.Response(200, content=body))


def test_no_matching_page_is_an_empty_result() -> None:
    assert search(lambda _: httpx.Response(200, json={"results": []})) == []


def test_no_key_never_falls_back_to_keyless_mode() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=ANSWER)

    with pytest.raises(WebSearchUnavailableException, match="not configured"):
        search(handler, settings=WebSearchSettings())

    assert requests == []
