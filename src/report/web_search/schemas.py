"""Pydantic shapes of search results, the same whichever vendor found them."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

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
