"""The one way into web search: search each topic behind a cache, write claims, check them."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time, timedelta

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from report.web_search.claims import verify_claims
from report.web_search.errors import WebSearchUnavailableException
from report.web_search.records import WIB, WebContext, WebTopic
from report.web_search.schemas import TopicSearch, WebResult
from report.web_search.writer import ClaimWriter
from shared.exceptions.errors import AppException
from shared.telemetry.tracing import Tracing, span

logger = logging.getLogger(__name__)

SearchProvider = Callable[[str], Awaitable[list[WebResult]]]

TOPIC_QUERIES: dict[WebTopic, str] = {
    "profile": "{name} profil perusahaan lini bisnis",
    "risks": "{name} risiko tantangan bisnis",
}

# Raise the version when a query or a search parameter changes, so old results are not reused.
CACHE_KEY = "websearch:v1:{topic}:{ticker}"
CACHE_DAYS = 30
EMPTY_CACHE_DAYS = 1

# Nginx gives up on a report after 180 seconds, and reading the request comes before this.
GATHER_TIMEOUT_SECONDS = 45.0


class WebSearch:
    """Gather verified web context about an issuer."""

    def __init__(
        self,
        redis: Redis,
        search: SearchProvider,
        write: ClaimWriter,
        tracing: Tracing | None = None,
    ) -> None:
        """Keep the cache, the search vendor and the claim writer to gather with."""
        self.redis = redis
        self.search = search
        self.write = write
        self.tracing = tracing

    async def gather(self, ticker: str, entity_name: str) -> WebContext:
        """Return the issuer's verified claims, or mark them unavailable when a step fails or is slow."""
        try:
            async with asyncio.timeout(GATHER_TIMEOUT_SECONDS):
                topics = await self._search_topics(ticker, entity_name)
                draft = await self.write(entity_name, topics)

            return WebContext(verify_claims(draft, topics), unavailable=False)
        # Vendors and models fail in unforeseen ways, and none of them may cost the user the report.
        except Exception as error:
            failure = (
                type(error)
                if isinstance(error, AppException)
                else WebSearchUnavailableException
            )
            logger.error(
                "web_context_unavailable",
                extra={
                    "error_code": failure.code,
                    "error_type": type(error).__name__,
                    "status_code": failure.status_code,
                },
                exc_info=error,
            )
            return WebContext((), unavailable=True)

    async def _search_topics(self, ticker: str, entity_name: str) -> list[TopicSearch]:
        """Search every topic at once, failing when any of them fails."""
        # Waits for all of them, so a topic already paid for still reaches the cache.
        outcomes = await asyncio.gather(
            *(
                self._cached_or_search(topic, ticker, query.format(name=entity_name))
                for topic, query in TOPIC_QUERIES.items()
            ),
            return_exceptions=True,
        )

        # ponytail: all-or-nothing; keep the topics that succeeded if partial context proves useful
        topics: list[TopicSearch] = []
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                raise outcome
            topics.append(outcome)

        return topics

    async def _cached_or_search(
        self, topic: WebTopic, ticker: str, query: str
    ) -> TopicSearch:
        """Return the topic's cached search, or search now and cache what was found."""
        key = CACHE_KEY.format(topic=topic, ticker=ticker)

        with span(
            self.tracing,
            "web-search",
            input={"query": query},
            metadata={"topic": topic},
        ) as observation:
            found = await self._read_cache(key)
            state = "miss" if found is None else "hit"

            # ponytail: two concurrent misses both search; add a lock if credits run short
            if found is None:
                found = TopicSearch(
                    topic=topic,
                    query=query,
                    results=await self.search(query),
                    searched_at=datetime.now(UTC),
                )
                await self._write_cache(key, found)

            if observation is not None:
                observation.update(
                    metadata={"topic": topic, "cache": state},
                    output=[result.url for result in found.results],
                )

        return found

    async def _read_cache(self, key: str) -> TopicSearch | None:
        """Read a cached search, or nothing when it is absent, unreadable or Redis is down."""
        try:
            cached = await self.redis.get(key)
            return None if cached is None else TopicSearch.model_validate_json(cached)
        except ValidationError:
            return None
        except RedisError as error:
            _log_cache_unavailable(error)
            return None

    async def _write_cache(self, key: str, found: TopicSearch) -> None:
        """Cache a search until its expiry, carrying on without it when Redis is down."""
        try:
            await self.redis.set(
                key, found.model_dump_json(), exat=int(expires_at(found).timestamp())
            )
        except RedisError as error:
            _log_cache_unavailable(error)


def expires_at(found: TopicSearch) -> datetime:
    """Return the Jakarta midnight at which a search is too old to reuse."""
    days = CACHE_DAYS if found.results else EMPTY_CACHE_DAYS
    last_day = found.searched_at.astimezone(WIB).date() + timedelta(days=days)
    return datetime.combine(last_day, time(), WIB)


def _log_cache_unavailable(error: RedisError) -> None:
    """Warn that Redis could not serve or keep a search."""
    logger.warning(
        "web_search_cache_unavailable", extra={"error_type": type(error).__name__}
    )
