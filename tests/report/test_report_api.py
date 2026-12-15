"""The report endpoint over real ASGI, signed in by session, with a fake intent agent."""

import asyncio
import json
from collections.abc import Callable
from typing import Literal

import pytest
from langchain_core.tools import BaseTool

from auth.records import AccessRole
from auth.services import UserService
from report.agents.intent import IntentAgent
from report.errors import LLMUnavailableException
from report.router import get_intent_agent
from report.schemas import LastYears, RequestIntent
from shared.resources import AppResources
from tests.auth.test_google_login import EMAIL, google_app, sign_in
from tests.extraction.test_ingest import (
    TEST_API_KEY,
    HTTPResult,
    database,
    raw_connection,
    request,
)
from tests.report.helpers import seed_filing

MANDIRI = "PT Bank Mandiri (Persero) Tbk."
PATH = "/v1/report"
CSRF = ((b"x-clarifin-csrf", b"1"), (b"sec-fetch-site", b"same-origin"))
API_KEY = (b"x-api-key", TEST_API_KEY.encode())

Credential = Literal["session", "session-no-csrf", "api-key", "none"]


async def resolved_agent(text: str, tool: BaseTool) -> RequestIntent:
    await tool.ainvoke({"query": "bank mandri"})
    return RequestIntent(
        status="resolved", ticker="BMRI", span=LastYears(years_count=2)
    )


async def not_found_agent(text: str, tool: BaseTool) -> RequestIntent:
    return RequestIntent(status="not_found")


def post(
    body: dict[str, str],
    agent: IntentAgent,
    *,
    credential: Credential = "session",
    role: AccessRole = AccessRole.USER,
    agent_factory: Callable[[], IntentAgent] | None = None,
) -> HTTPResult:
    async def scenario() -> HTTPResult:
        async with database() as engine, google_app(engine) as app:
            async with raw_connection(engine) as connection:
                await seed_filing(connection, "BMRI", MANDIRI, 2024, 4)
                await seed_filing(connection, "BMRI", MANDIRI, 2025, 4)
                await seed_filing(connection, "BMRI", MANDIRI, 2026, 3)

            resources = app.state.resources
            assert isinstance(resources, AppResources)
            await UserService(resources.sessions, resources.redis).add_user(EMAIL, role)
            cookie = await sign_in(app)

            headers = {
                "session": (cookie, *CSRF),
                "session-no-csrf": (cookie,),
                "api-key": (API_KEY,),
                "none": (),
            }[credential]
            app.dependency_overrides[get_intent_agent] = agent_factory or (
                lambda: agent
            )
            return await request(
                app,
                json.dumps(body).encode(),
                content_type="application/json",
                path=PATH,
                headers=headers,
            )

    return asyncio.run(scenario())


def test_report_returns_a_downloadable_pdf() -> None:
    result = post(
        {"text": "Buat report untuk bank mandri selama 2 tahun"}, resolved_agent
    )

    assert result.status == 200
    headers = dict(result.headers)
    assert headers[b"content-type"] == b"application/pdf"
    assert headers[b"content-disposition"] == (
        b'attachment; filename="BMRI_2024-2025.pdf"'
    )
    assert result.body.startswith(b"%PDF-")
    assert b"BMRI" in result.body


@pytest.mark.parametrize("credential", ["api-key", "none"])
def test_report_needs_a_signed_in_session(credential: Credential) -> None:
    result = post(
        {"text": "report bank mandiri"}, resolved_agent, credential=credential
    )

    assert result.status == 401


def unavailable_agent() -> IntentAgent:
    raise LLMUnavailableException()


def test_report_authenticates_before_building_the_agent() -> None:
    result = post(
        {"text": "report bank mandiri"},
        resolved_agent,
        credential="none",
        agent_factory=unavailable_agent,
    )

    assert result.status == 401


def test_report_needs_the_csrf_guard() -> None:
    result = post(
        {"text": "report bank mandiri"}, resolved_agent, credential="session-no-csrf"
    )

    assert result.status == 403
    assert json.loads(result.body)["error"]["code"] == "CSRF_REJECTED"


def test_report_refuses_an_uploader_session() -> None:
    result = post(
        {"text": "report bank mandiri"}, resolved_agent, role=AccessRole.UPLOADER
    )

    assert result.status == 403
    assert json.loads(result.body)["error"]["code"] == "FORBIDDEN"


def test_report_error_envelope() -> None:
    result = post({"text": "report perusahaan entah"}, not_found_agent)

    assert result.status == 404
    assert json.loads(result.body)["error"]["code"] == "ISSUER_NOT_FOUND"


def test_report_rejects_empty_text() -> None:
    result = post({"text": ""}, resolved_agent)

    assert result.status == 422
    assert json.loads(result.body)["error"]["code"] == "REQUEST_VALIDATION_ERROR"
