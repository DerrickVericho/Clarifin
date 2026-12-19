"""HTTP endpoint that turns a free-text report request into a PDF."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from auth.dependencies import require_role
from auth.records import AccessRole, Principal
from report.agents.intent import IntentAgent
from report.dependencies import Resources, get_intent_agent, get_web_search
from report.pdf.report import render_report, report_filename
from report.schemas import ResolveRequestBody
from report.services import ReportRequestService
from report.web_search.service import WebSearch
from shared.exceptions.exception_handlers import ExceptionResponse
from shared.telemetry.logging import request_id_context
from shared.telemetry.tracing import span

router = APIRouter(prefix="/report", tags=["report"])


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
    _caller: Annotated[
        Principal,
        Depends(require_role(AccessRole.ADMIN, AccessRole.USER, session_only=True)),
    ],
    resources: Resources,
    agent: Annotated[IntentAgent, Depends(get_intent_agent)],
    web_search: Annotated[WebSearch, Depends(get_web_search)],
) -> Response:
    """Resolve the request, gather web context and answer with the report PDF."""
    with span(
        resources.tracing,
        "report",
        input={"text": body.text},
        metadata={"request_id": request_id_context.get() or ""},
    ) as root:
        resolved, context = await ReportRequestService(resources.sessions).prepare(
            body.text, agent, web_search
        )
        if root is not None:
            root.update(
                output={
                    **resolved.model_dump(mode="json"),
                    "web_claims": len(context.claims),
                }
            )

    return Response(
        render_report(resolved, context),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{report_filename(resolved)}"'
        },
    )
