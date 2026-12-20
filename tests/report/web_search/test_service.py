"""Gathering web context: what is searched, cached, dropped and reported as unavailable."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from uuid import uuid4

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from redis.asyncio import Redis

from report.errors import LLMUnavailableException
from report.web_search import service
from report.web_search.errors import WebSearchUnavailableException
from report.web_search.records import WIB, WebContext
from report.web_search.schemas import ClaimDraft, ContextDraft, TopicSearch, WebResult
from report.web_search.service import WebSearch, expires_at
from shared.config.settings import RedisSettings
from shared.resources import create_redis_client
from tests.auth.test_google_login import UNREACHABLE_REDIS
from tests.shared.telemetry.test_tracing import finished, metadata, tracing_with

NAME = "PT Contoh Tbk"
URL = "https://news.example/a"
PAGE = WebResult(title="t", url=URL, content="Perseroan memiliki 50 cabang.")
BACKED = ClaimDraft(topic="profile", text="Ada 50 cabang.", source_url=URL)
UNBACKED = ClaimDraft(topic="profile", text="Ada 60 cabang.", source_url=URL)


@dataclass
class Fakes:
    """A search and a writer that record how they were called."""

    fail_on: str | None = None
    claims: list[ClaimDraft] = field(default_factory=lambda: [BACKED])
    queries: list[str] = field(default_factory=list)
    written: list[tuple[str, Sequence[TopicSearch]]] = field(default_factory=list)

    async def search(self, query: str) -> list[WebResult]:
        self.queries.append(query)
        if self.fail_on is not None and self.fail_on in query:
            raise WebSearchUnavailableException()
        return [PAGE]

    async def write(self, name: str, topics: Sequence[TopicSearch]) -> ContextDraft:
        self.written.append((name, topics))
        return ContextDraft(claims=self.claims)


def keys(ticker: str) -> dict[str, str]:
    return {topic: f"websearch:v1:{topic}:{ticker}" for topic in ("profile", "risks")}


@asynccontextmanager
async def redis_for(ticker: str) -> AsyncIterator[Redis]:
    """Open the real Redis and remove this ticker's keys afterwards."""
    redis = create_redis_client(RedisSettings())
    try:
        yield redis
    finally:
        await redis.delete(*keys(ticker).values())
        await redis.aclose()


def with_redis[T](scenario: Callable[[Redis, str], Awaitable[T]]) -> T:
    """Run a scenario on the real Redis under a ticker no other test uses."""

    async def run() -> T:
        ticker = uuid4().hex[:8]
        async with redis_for(ticker) as redis:
            return await scenario(redis, ticker)

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("searched_at", "results", "reset"),
    [
        pytest.param(
            datetime(2026, 12, 10, 10, tzinfo=WIB), [PAGE], date(2027, 1, 9), id="found"
        ),
        pytest.param(
            datetime(2026, 12, 10, 10, tzinfo=WIB), [], date(2026, 12, 11), id="empty"
        ),
        pytest.param(
            datetime(2026, 12, 10, 18, tzinfo=UTC),
            [],
            date(2026, 12, 12),
            id="already the next day in Jakarta",
        ),
        pytest.param(
            datetime(2026, 12, 10, 23, 59, tzinfo=WIB),
            [],
            date(2026, 12, 11),
            id="a minute before midnight",
        ),
    ],
)
def test_cache_expires_at_a_jakarta_midnight(
    searched_at: datetime, results: list[WebResult], reset: date
) -> None:
    found = TopicSearch(
        topic="profile", query="q", searched_at=searched_at, results=results
    )

    assert expires_at(found) == datetime.combine(reset, time(), WIB)


def test_first_gather_searches_every_topic_and_caches_each_until_it_expires() -> None:
    fakes = Fakes()

    async def scenario(redis: Redis, ticker: str) -> None:
        context = await WebSearch(redis, fakes.search, fakes.write).gather(ticker, NAME)

        assert [claim.text for claim in context.claims] == ["Ada 50 cabang."]
        assert context.unavailable is False
        for topic, key in keys(ticker).items():
            cached = TopicSearch.model_validate_json(await redis.get(key))
            assert cached.topic == topic
            assert cached.results == [PAGE]
            assert await redis.expiretime(key) == int(expires_at(cached).timestamp())

    with_redis(scenario)

    assert sorted(fakes.queries) == [
        f"{NAME} profil perusahaan lini bisnis",
        f"{NAME} risiko tantangan bisnis",
    ]
    ((name, topics),) = fakes.written
    assert name == NAME
    assert [topic.topic for topic in topics] == ["profile", "risks"]


def test_second_gather_does_not_search_even_under_a_new_company_name() -> None:
    fakes = Fakes()

    async def scenario(redis: Redis, ticker: str) -> tuple[WebContext, WebContext]:
        web = WebSearch(redis, fakes.search, fakes.write)
        return await web.gather(ticker, NAME), await web.gather(ticker, "PT Baru Tbk")

    first, second = with_redis(scenario)

    assert first == second
    assert len(fakes.queries) == 2
    assert len(fakes.written) == 2


def test_only_the_expired_topic_is_searched_again() -> None:
    fakes = Fakes()

    async def scenario(redis: Redis, ticker: str) -> None:
        web = WebSearch(redis, fakes.search, fakes.write)
        await web.gather(ticker, NAME)
        fakes.queries.clear()
        await redis.delete(keys(ticker)["risks"])
        await web.gather(ticker, NAME)

    with_redis(scenario)

    assert fakes.queries == [f"{NAME} risiko tantangan bisnis"]


def test_unreadable_cache_entry_is_searched_again() -> None:
    fakes = Fakes()

    async def scenario(redis: Redis, ticker: str) -> None:
        key = keys(ticker)["profile"]
        await redis.set(key, "not json")
        await WebSearch(redis, fakes.search, fakes.write).gather(ticker, NAME)

        assert TopicSearch.model_validate_json(await redis.get(key)).results == [PAGE]

    with_redis(scenario)

    assert len(fakes.queries) == 2


def test_unreachable_redis_still_searches(caplog: pytest.LogCaptureFixture) -> None:
    fakes = Fakes()

    async def scenario() -> WebContext:
        redis = create_redis_client(UNREACHABLE_REDIS)
        try:
            return await WebSearch(redis, fakes.search, fakes.write).gather("X", NAME)
        finally:
            await redis.aclose()

    context = asyncio.run(scenario())

    assert context.unavailable is False
    assert len(context.claims) == 1
    warnings = [
        r for r in caplog.records if r.getMessage() == "web_search_cache_unavailable"
    ]
    assert warnings
    assert {r.levelno for r in warnings} == {logging.WARNING}
    # A closed port is refused on Linux and times out on Windows.
    assert warnings[0].__dict__["error_type"] in {"ConnectionError", "TimeoutError"}


def test_unbacked_claims_are_dropped() -> None:
    fakes = Fakes(claims=[UNBACKED, BACKED])

    async def scenario(redis: Redis, ticker: str) -> WebContext:
        return await WebSearch(redis, fakes.search, fakes.write).gather(ticker, NAME)

    assert [claim.text for claim in with_redis(scenario).claims] == ["Ada 50 cabang."]


def unavailable_record(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    """Return the one error line logged when web context could not be gathered."""
    (record,) = [
        r for r in caplog.records if r.getMessage() == "web_context_unavailable"
    ]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    return record


def test_failed_search_is_logged_as_503_and_not_cached(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fakes = Fakes(fail_on="risiko")

    async def scenario(redis: Redis, ticker: str) -> tuple[WebContext, list[bool]]:
        context = await WebSearch(redis, fakes.search, fakes.write).gather(ticker, NAME)
        cached = [await redis.exists(key) == 1 for key in keys(ticker).values()]
        return context, cached

    context, cached = with_redis(scenario)

    assert context == WebContext((), unavailable=True)
    # The topic that was found, and paid for, stays cached for the next request.
    assert cached == [True, False]
    assert fakes.written == []
    record = unavailable_record(caplog)
    assert record.__dict__["error_code"] == "WEB_SEARCH_UNAVAILABLE"
    assert record.__dict__["error_type"] == "WebSearchUnavailableException"
    assert record.__dict__["status_code"] == 503


def test_writer_failure_is_marked_unavailable(caplog: pytest.LogCaptureFixture) -> None:
    async def broken(name: str, topics: Sequence[TopicSearch]) -> ContextDraft:
        raise LLMUnavailableException()

    async def scenario(redis: Redis, ticker: str) -> WebContext:
        return await WebSearch(redis, Fakes().search, broken).gather(ticker, NAME)

    assert with_redis(scenario) == WebContext((), unavailable=True)
    assert unavailable_record(caplog).__dict__["error_code"] == "LLM_UNAVAILABLE"


@pytest.mark.parametrize("broken", ["search", "cache", "write", "verify"])
def test_unexpected_failure_is_marked_unavailable(
    broken: str, caplog: pytest.LogCaptureFixture
) -> None:
    # A lone surrogate cannot be stored as JSON, and an unclosed bracket is no valid host.
    page = PAGE.model_copy(
        update={"cache": {"content": "\ud83d"}, "verify": {"url": "http://[bad/x"}}.get(
            broken, {}
        )
    )
    draft = BACKED.model_copy(update={"source_url": page.url})

    async def search(query: str) -> list[WebResult]:
        if broken == "search":
            raise TypeError("vendor surprise")
        return [page]

    async def write(name: str, topics: Sequence[TopicSearch]) -> ContextDraft:
        if broken == "write":
            raise IndexError("no choices")
        return ContextDraft(claims=[draft])

    async def scenario(redis: Redis, ticker: str) -> WebContext:
        return await WebSearch(redis, search, write).gather(ticker, NAME)

    assert with_redis(scenario) == WebContext((), unavailable=True)
    record = unavailable_record(caplog)
    assert record.__dict__["error_code"] == "WEB_SEARCH_UNAVAILABLE"
    assert record.__dict__["status_code"] == 503


@pytest.mark.parametrize("slow", ["search", "write"])
def test_running_out_of_time_is_marked_unavailable(
    slow: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(service, "GATHER_TIMEOUT_SECONDS", 0.5)
    fakes = Fakes()

    async def slow_search(query: str) -> list[WebResult]:
        await asyncio.sleep(30)
        return [PAGE]

    async def slow_write(name: str, topics: Sequence[TopicSearch]) -> ContextDraft:
        await asyncio.sleep(30)
        return ContextDraft()

    async def scenario(redis: Redis, ticker: str) -> tuple[WebContext, int]:
        web = WebSearch(
            redis,
            slow_search if slow == "search" else fakes.search,
            slow_write if slow == "write" else fakes.write,
        )
        context = await web.gather(ticker, NAME)
        return context, await redis.exists(*keys(ticker).values())

    context, cached = with_redis(scenario)

    assert context == WebContext((), unavailable=True)
    assert cached == (0 if slow == "search" else 2)
    record = unavailable_record(caplog)
    assert record.__dict__["error_code"] == "WEB_SEARCH_UNAVAILABLE"
    assert record.__dict__["error_type"] == "TimeoutError"
    assert record.__dict__["status_code"] == 503


def test_spans_record_topic_and_cache_state() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)
    fakes = Fakes()

    async def scenario(redis: Redis, ticker: str) -> None:
        web = WebSearch(redis, fakes.search, fakes.write, tracing)
        await web.gather(ticker, NAME)
        await web.gather(ticker, NAME)

    with_redis(scenario)

    spans = [s for s in finished(tracing, exporter) if s.name == "web-search"]
    assert sorted(
        (str(metadata(s, "cache")), str(metadata(s, "topic"))) for s in spans
    ) == [("hit", "profile"), ("hit", "risks"), ("miss", "profile"), ("miss", "risks")]
