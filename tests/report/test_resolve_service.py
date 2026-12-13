"""Resolving a report request with a fake intent agent against real Postgres."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from langchain_core.tools import BaseTool

from report.agents.intent import IntentAgent
from report.errors import (
    AmbiguousIssuerException,
    IssuerNotFoundException,
    LLMUnavailableException,
    NotAReportRequestException,
)
from report.schemas import LastYears, RequestIntent, ResolvedRequest
from report.services import ReportRequestService
from shared.exceptions.errors import AppException
from tests.extraction.test_ingest import database, raw_connection, sessions
from tests.report.helpers import seed_filing

MANDIRI = "PT Bank Mandiri (Persero) Tbk."

Script = Callable[[BaseTool], Awaitable[RequestIntent]]


def fake_agent(script: Script) -> IntentAgent:
    async def agent(text: str, tool: BaseTool) -> RequestIntent:
        return await script(tool)

    return agent


def resolve(
    agent: IntentAgent, text: str = "buat report bank mandiri"
) -> ResolvedRequest:
    async def scenario() -> ResolvedRequest:
        async with database() as engine:
            async with raw_connection(engine) as connection:
                await seed_filing(connection, "BMRI", MANDIRI, 2024, 4)
                await seed_filing(connection, "BMRI", MANDIRI, 2025, 4)

            return await ReportRequestService(sessions(engine)).resolve(text, agent)

    return asyncio.run(scenario())


def test_resolved_request_returns_years() -> None:
    async def script(tool: BaseTool) -> RequestIntent:
        await tool.ainvoke({"query": "bank mandri"})
        return RequestIntent(
            status="resolved", ticker="BMRI", span=LastYears(years_count=2)
        )

    assert resolve(fake_agent(script)) == ResolvedRequest(
        ticker="BMRI",
        entity_name=MANDIRI,
        fiscal_years=[2024, 2025],
        available_fiscal_years=[2024, 2025],
        missing_fiscal_years=[],
        latest_interim=None,
    )


def test_ticker_never_returned_by_tool_is_rejected() -> None:
    async def script(tool: BaseTool) -> RequestIntent:
        return RequestIntent(status="resolved", ticker="BMRI")

    with pytest.raises(LLMUnavailableException):
        resolve(fake_agent(script))


def test_ambiguous_lists_last_candidates() -> None:
    async def script(tool: BaseTool) -> RequestIntent:
        await tool.ainvoke({"query": "bank mandiri"})
        return RequestIntent(status="ambiguous")

    with pytest.raises(AmbiguousIssuerException) as raised:
        resolve(fake_agent(script))

    assert f"BMRI — {MANDIRI}" in str(raised.value)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        ("not_found", IssuerNotFoundException),
        ("not_a_report", NotAReportRequestException),
    ],
)
def test_not_found_and_not_a_report_map_to_errors(
    status: str, error: type[AppException]
) -> None:
    async def script(tool: BaseTool) -> RequestIntent:
        return RequestIntent.model_validate({"status": status})

    with pytest.raises(error):
        resolve(fake_agent(script))
