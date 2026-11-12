"""HTTP upload endpoint for filing ingestion."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, UploadFile

from auth.dependencies import require_role
from auth.records import AccessRole, Principal
from extraction.errors import IngestUnavailableException, InvalidUploadRequestException
from extraction.schemas import IngestResult
from extraction.services import ExtractionService
from shared.exceptions.exception_handlers import ExceptionResponse
from shared.resources import AppResources, get_resources

router = APIRouter()


@router.post(
    "/filings",
    response_model=IngestResult,
    status_code=201,
    responses={
        200: {"model": IngestResult},
        400: {"model": ExceptionResponse},
        401: {"model": ExceptionResponse},
        403: {"model": ExceptionResponse},
        413: {"model": ExceptionResponse},
        422: {"model": ExceptionResponse},
        500: {"model": ExceptionResponse},
        503: {"model": ExceptionResponse},
    },
)
async def upload_filing(
    request: Request,
    response: Response,
    file: UploadFile,
    resources: Annotated[AppResources | None, Depends(get_resources)],
    _caller: Annotated[
        Principal, Depends(require_role(AccessRole.ADMIN, AccessRole.UPLOADER))
    ],
) -> IngestResult:
    """Ingest one issuer's ZIP and return its committed filing summary."""
    try:
        form = await request.form()
        if len(form.multi_items()) != 1 or form.get("file") is not file:
            raise InvalidUploadRequestException()
        if resources is None:
            raise IngestUnavailableException()

        service = ExtractionService(resources.sessions, resources.upload_limits)
        result = await service.ingest_package(file.file)
    finally:
        await file.close()

    response.status_code = 201 if result.status == "ingested" else 200
    return IngestResult.model_validate(result, from_attributes=True)
