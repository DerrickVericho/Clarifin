"""FastAPI dependencies that wire the report feature from the app's resources."""

from typing import Annotated

from fastapi import Depends

from report.agents.intent import IntentAgent, llm_intent_agent
from report.errors import ReportUnavailableException
from report.llm.client import create_llm_clients
from report.web_search.service import WebSearch
from report.web_search.tavily import tavily_search
from report.web_search.writer import llm_claim_writer
from shared.resources import AppResources, get_resources


def require_resources(
    resources: Annotated[AppResources | None, Depends(get_resources)],
) -> AppResources:
    """Return the running app's resources, or 503 outside the lifespan."""
    if resources is None:
        raise ReportUnavailableException()

    return resources


Resources = Annotated[AppResources, Depends(require_resources)]


# Each request builds its own model clients and nothing closes them; shared app-level clients could replace this.
def get_intent_agent(resources: Resources) -> IntentAgent:
    """Build the agent that reads the request, on the configured model."""
    clients = create_llm_clients(
        resources.llm.routing.llm_intent_provider, resources.llm
    )
    return llm_intent_agent(clients, resources.tracing)


def get_web_search(resources: Resources) -> WebSearch:
    """Build the web search, whose missing keys only fail once it is used."""
    clients = create_llm_clients(
        resources.llm.routing.llm_context_provider, resources.llm
    )
    return WebSearch(
        resources.redis,
        tavily_search(resources.websearch),
        llm_claim_writer(clients, resources.tracing),
        resources.tracing,
    )
