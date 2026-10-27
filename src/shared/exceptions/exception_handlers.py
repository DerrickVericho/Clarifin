"""Configure global request exception handlers and their JSON responses."""

import logging
from collections.abc import Mapping
from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from shared.exceptions.error_statuses import APP_ERROR_STATUSES
from shared.exceptions.errors import AppException

_logger = logging.getLogger(__name__)


class ValidationDetail(BaseModel):
    """Safe location and reason for one invalid request field."""

    field: str
    message: str


class ExceptionDetail(BaseModel):
    """HTTP status, stable code, safe message, and validation details."""

    status_code: int
    code: str
    message: str
    details: list[ValidationDetail] | None = None


class ExceptionResponse(BaseModel):
    """Public failure body without internal paths or database errors."""

    error: ExceptionDetail


def error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    details: list[ValidationDetail] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Serialize a safe error for handlers and ASGI middleware."""
    body = ExceptionResponse(
        error=ExceptionDetail(
            status_code=status_code, code=code, message=message, details=details
        )
    )
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(exclude_none=True),
        headers=headers,
    )


def app_error_response(failure: AppException) -> JSONResponse:
    """Log one application failure once and serialize its safe public response."""
    fields = {"error_code": failure.code, "error_type": type(failure).__name__}
    status_code = APP_ERROR_STATUSES.get(failure.code)

    if status_code is None:
        _logger.error("unmapped_application_exception", exc_info=failure, extra=fields)
        return error_response(500, "INTERNAL_ERROR", "Internal server error")
    if status_code >= 500:
        _logger.error("application_failure", exc_info=failure, extra=fields)
        return error_response(status_code, failure.code, failure.default_message)

    # An anticipated rejection needs its reason in the log, not a traceback.
    _logger.info(
        "application_rejection", extra={**fields, "error_message": str(failure)}
    )
    return error_response(status_code, failure.code, str(failure))


async def handle_app_exception(_request: Request, exc: Exception) -> JSONResponse:
    """Map one custom application exception to its HTTP response."""
    return app_error_response(cast(AppException, exc))


async def handle_http_exception(_request: Request, exc: Exception) -> JSONResponse:
    """Serialize FastAPI and Starlette HTTP exceptions consistently."""
    failure = cast(StarletteHTTPException, exc)
    message = (
        str(failure.detail) if failure.status_code < 500 else "Internal server error"
    )
    if failure.status_code >= 500:
        _logger.error("HTTP exception", exc_info=exc)
    return error_response(
        failure.status_code,
        f"HTTP_{failure.status_code}",
        message,
        headers=failure.headers,
    )


async def handle_validation_exception(
    _request: Request, exc: Exception
) -> JSONResponse:
    """Return request validation locations without echoing supplied input."""
    failure = cast(RequestValidationError, exc)
    details = [
        ValidationDetail(
            field=".".join(str(part) for part in issue["loc"]),
            message=issue["msg"],
        )
        for issue in failure.errors()
    ]
    return error_response(
        422,
        "REQUEST_VALIDATION_ERROR",
        "Request validation failed",
        details=details,
    )


async def handle_unexpected_exception(
    _request: Request, exc: Exception
) -> JSONResponse:
    """Log and hide a failure that escaped the request logging boundary."""
    _logger.error("unhandled_request_exception", exc_info=exc)
    return error_response(500, "INTERNAL_ERROR", "Internal server error")


def configure_exception_handlers(app: FastAPI) -> None:
    """Install the three error layers and request validation handling."""
    app.add_exception_handler(AppException, handle_app_exception)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_exception)
    app.add_exception_handler(Exception, handle_unexpected_exception)
