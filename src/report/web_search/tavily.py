"""Search the web through the Tavily SDK; the only module that knows about Tavily."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx
from pydantic import TypeAdapter
from tavily import AsyncTavilyClient
from tavily.errors import (
    BadRequestError,
    ForbiddenError,
    InvalidAPIKeyError,
    UsageLimitExceededError,
)
from tavily.errors import TimeoutError as TavilyTimeoutError

from report.web_search.errors import WebSearchUnavailableException
from report.web_search.records import WebTopic
from report.web_search.schemas import WebResult
from shared.config.settings import WebSearchSettings

TOPIC_PARAMETERS: dict[WebTopic, dict[str, str]] = {
    "profile": {"topic": "general", "country": "indonesia"},
    "news": {"topic": "news", "time_range": "year"},
    "risks": {"topic": "general", "country": "indonesia"},
}
MAX_RESULTS = 5
CHUNKS_PER_SOURCE = 3

_RESULTS = TypeAdapter(list[WebResult])


def tavily_search(
    settings: WebSearchSettings, http: httpx.AsyncClient | None = None
) -> Callable[[WebTopic, str], Awaitable[list[WebResult]]]:
    """Build a search that asks Tavily, over the given HTTP client when there is one."""

    async def search(topic: WebTopic, query: str) -> list[WebResult]:
        """Search one topic, turning every vendor failure into one exception."""
        # Without a key the SDK silently searches in its rate-limited keyless mode.
        if settings.tavily_api_key is None:
            raise WebSearchUnavailableException("Tavily is not configured")

        try:
            async with AsyncTavilyClient(
                api_key=settings.tavily_api_key.get_secret_value(),
                api_base_url=str(settings.tavily_base_url),
                client=http,
            ) as client:
                answer = await client.search(
                    query,
                    search_depth="advanced",
                    max_results=MAX_RESULTS,
                    chunks_per_source=CHUNKS_PER_SOURCE,
                    include_raw_content=False,
                    timeout=settings.tavily_timeout_seconds,
                    **TOPIC_PARAMETERS[topic],
                )

            return _RESULTS.validate_python(answer["results"])
        except (
            InvalidAPIKeyError,
            ForbiddenError,
            UsageLimitExceededError,
            BadRequestError,
            TavilyTimeoutError,
            # The SDK lets connection errors, 5xx answers and unexpected JSON through as they are.
            httpx.HTTPError,
            ValueError,
            AttributeError,
        ) as error:
            raise WebSearchUnavailableException("Tavily search failed") from error

    return search
