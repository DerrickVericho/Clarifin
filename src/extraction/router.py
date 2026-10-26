"""HTTP upload endpoint for filing ingestion."""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from extraction.errors import IngestUnavailableException, InvalidUploadRequestException
from extraction.schemas import IngestResult
from extraction.services import ExtractionService
from shared.config.settings import UploadSettings
from shared.exceptions.exception_handlers import ExceptionResponse

router = APIRouter()


def get_extraction_service(request: Request) -> ExtractionService | None:
    """Build the ingest service, or nothing while the application has no database."""
    sessions = cast(
        async_sessionmaker[AsyncSession] | None,
        getattr(request.app.state, "db_sessions", None),
    )
    if sessions is None:
        # Returning None keeps request validation ahead of availability:
        # raising here would answer a malformed request with 503 instead of 422.
        return None

    # Read lazily: an eager default would reparse `.env` on every request.
    limits = cast(
        UploadSettings | None, getattr(request.app.state, "upload_limits", None)
    )
    return ExtractionService(sessions, limits or UploadSettings())


@router.post(
    "/filings",
    response_model=IngestResult,
    status_code=201,
    responses={
        200: {"model": IngestResult},
        400: {"model": ExceptionResponse},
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
    service: Annotated[ExtractionService | None, Depends(get_extraction_service)],
) -> IngestResult:
    """Ingest one issuer's ZIP and return its committed filing summary."""
    try:
        form = await request.form()
        if len(form.multi_items()) != 1 or form.get("file") is not file:
            raise InvalidUploadRequestException()
        if service is None:
            raise IngestUnavailableException()

        result = await service.ingest_package(file.file)
    finally:
        await file.close()

    response.status_code = 201 if result.status == "ingested" else 200
    return IngestResult.model_validate(result, from_attributes=True)
