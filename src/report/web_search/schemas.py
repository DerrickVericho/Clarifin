"""Pydantic shapes of search results, the same for every vendor, and of drafted claims."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from report.web_search.records import WebTopic


class WebResult(BaseModel):
    """One page a search found, with the passages that match the query."""

    title: str
    url: str
    content: str
    published_date: str | None = None


class TopicSearch(BaseModel):
    """What one topic's search found, and when it was searched."""

    topic: WebTopic
    query: str
    searched_at: datetime
    results: list[WebResult]


class ClaimDraft(BaseModel):
    """One claim as the LLM wrote it, with the passage it says backs it."""

    topic: WebTopic
    text: str
    source_url: str
    quote: str


class ContextDraft(BaseModel):
    """Every claim the LLM wrote from the search results, not checked yet."""

    claims: list[ClaimDraft] = Field(default_factory=list)
