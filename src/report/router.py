"""HTTP endpoint that turns a free-text report request into a PDF."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from auth.dependencies import require_role
from auth.records import AccessRole, Principal
from report.agents.intent import IntentAgent, llm_intent_agent
from report.agents.llm_client import create_llm_clients
from report.errors import ReportUnavailableException
from report.pdf import render_placeholder, report_filename
from report.schemas import ResolveRequestBody
from report.services import ReportRequestService
from shared.exceptions.exception_handlers import ExceptionResponse
from shared.resources import AppResources, get_resources
from shared.telemetry.logging import request_id_context
from shared.telemetry.tracing import span

router = APIRouter(prefix="/report", tags=["report"])


def get_intent_agent(
    resources: Annotated[AppResources | None, Depends(get_resources)],
) -> IntentAgent:
    """Build the intent agent on the configured model for this request."""
    if resources is None:
        raise ReportUnavailableException()

    # Each request builds its own clients and nothing is closed here; a shared app-level client could replace this.
    return llm_intent_agent(
        create_llm_clients(resources.llm.routing.llm_intent_provider, resources.llm),
        resources.tracing,
    )


@router.post(
    "",
    response_class=Response,
    responses={
        200: {
            "description": "The report as a PDF download",
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        401: {"model": ExceptionResponse},
        403: {"model": ExceptionResponse},
        404: {"model": ExceptionResponse},
        409: {"model": ExceptionResponse},
        422: {"model": ExceptionResponse},
        503: {"model": ExceptionResponse},
    },
)
async def create_report(
    body: ResolveRequestBody,
    resources: Annotated[AppResources | None, Depends(get_resources)],
    _caller: Annotated[
        Principal,
        Depends(require_role(AccessRole.ADMIN, AccessRole.USER, session_only=True)),
    ],
    agent: Annotated[IntentAgent, Depends(get_intent_agent)],
) -> Response:
    """Resolve the request against stored filings and answer with its report PDF."""
    if resources is None:
        raise ReportUnavailableException()

    with span(
        resources.tracing,
        "report",
        input={"text": body.text},
        metadata={"request_id": request_id_context.get() or ""},
    ) as root:
        resolved = await ReportRequestService(resources.sessions).resolve(
            body.text, agent
        )
        if root is not None:
            root.update(output=resolved.model_dump(mode="json"))

    return Response(
        render_placeholder(resolved),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{report_filename(resolved)}"'
        },
    )
