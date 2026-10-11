"""HTTP upload boundary and safe exception mapping."""

from __future__ import annotations

import logging
from tempfile import SpooledTemporaryFile
from typing import cast

import asyncpg
from fastapi import APIRouter, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from extraction.archive import UploadLimits
from extraction.parser.errors import (
    ArchiveError,
    MissingDEIError,
    PackageError,
    UploadLimitError,
)
from extraction.schemas import ErrorDetail, ErrorResponse, IngestResult
from extraction.services import ingest_package

router = APIRouter()


def _error(status: int, code: str, message: str) -> JSONResponse:
    """Build one public error response.

    Args:
        status: HTTP failure status.
        code: Stable machine-readable failure code.
        message: Safe human-readable reason.
    Returns:
        Serialized error body.
    """
    body = ErrorResponse(error=ErrorDetail(code=code, message=message))
    return JSONResponse(status_code=status, content=body.model_dump())


class UploadBodyLimitMiddleware:
    """Bound the whole multipart body before FastAPI starts parsing it."""

    def __init__(self, app: ASGIApp) -> None:
        """Retain the downstream ASGI application.

        Args:
            app: Downstream application.
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Spool a bounded upload body, including requests without Content-Length.

        Args:
            scope: ASGI request scope.
            receive: Incoming request messages.
            send: Outgoing response messages.
        """
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"].rstrip("/") != "/filings"
        ):
            await self.app(scope, receive, send)
            return
        limits = cast(UploadLimits, scope["app"].state.upload_limits)
        maximum = limits.compressed_bytes + 64 * 1024
        size = 0
        with SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as body:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > maximum:
                    await _error(
                        413,
                        "UPLOAD_LIMIT_EXCEEDED",
                        "Upload exceeds the request size limit",
                    )(scope, receive, send)
                    return
                await run_in_threadpool(body.write, chunk)
                if not message.get("more_body", False):
                    break
            await run_in_threadpool(body.seek, 0)

            async def replay() -> Message:
                """Replay the bounded body to multipart parsing.

                Returns:
                    Next request chunk.
                """
                data = await run_in_threadpool(body.read, 64 * 1024)
                return {
                    "type": "http.request",
                    "body": data,
                    "more_body": body.tell() < size,
                }

            await self.app(scope, replay, send)


@router.post(
    "/filings",
    response_model=IngestResult,
    status_code=201,
    responses={
        200: {"model": IngestResult},
        400: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def upload_filing(
    request: Request, response: Response, file: UploadFile
) -> IngestResult | JSONResponse:
    """Ingest one issuer's ZIP and return its committed filing summary.

    Args:
        request: Application context containing database and upload settings.
        response: Success response whose status distinguishes duplicates.
        file: Multipart ZIP uploaded under the file field.
    Returns:
        Committed filing summary or safe structured error.
    """
    pool = cast(asyncpg.Pool, request.app.state.db_pool)
    limits = cast(UploadLimits, request.app.state.upload_limits)
    try:
        form = await request.form()
        if len(form.multi_items()) != 1 or form.get("file") is not file:
            return _error(
                400, "INVALID_REQUEST", "Upload exactly one file under the file field"
            )
        result = await ingest_package(pool, file.file, limits)
    except UploadLimitError as exc:
        return _error(413, "UPLOAD_LIMIT_EXCEEDED", str(exc))
    except MissingDEIError as exc:
        return _error(400, "MISSING_DEI", str(exc))
    except ArchiveError as exc:
        return _error(400, "INVALID_ARCHIVE", str(exc))
    except PackageError as exc:
        return _error(422, "INVALID_FILING", str(exc))
    except (
        asyncpg.InterfaceError,
        asyncpg.PostgresConnectionError,
        OSError,
        TimeoutError,
    ):
        logging.getLogger(__name__).exception(
            "Filing ingestion infrastructure unavailable"
        )
        return _error(
            503, "SERVICE_UNAVAILABLE", "Filing ingestion is temporarily unavailable"
        )
    except Exception:
        logging.getLogger(__name__).exception("Filing ingestion failed")
        return _error(
            500,
            "INGEST_FAILED",
            "Filing ingestion failed; no partial filing was committed",
        )
    finally:
        await file.close()
    response.status_code = 201 if result.status == "ingested" else 200
    return IngestResult.model_validate(result, from_attributes=True)
