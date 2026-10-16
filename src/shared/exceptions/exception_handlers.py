"""Configure global request exception handlers and their JSON responses."""

import logging
from collections.abc import Mapping
from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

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


async def handle_app_exception(request: Request, exc: Exception) -> JSONResponse:
    """Map one custom application exception to its HTTP response."""
    failure = cast(AppException, exc)
    statuses = cast(
        Mapping[type[AppException], int], request.app.state.app_error_statuses
    )
    status_code = next(
        (statuses[base] for base in type(failure).__mro__ if base in statuses),
        None,
    )
    if status_code is None:
        _logger.error(
            "Unmapped application exception: %s", type(failure).__name__, exc_info=exc
        )
        return error_response(500, "INTERNAL_ERROR", "Internal server error")
    if status_code >= 500:
        _logger.error("Application exception: %s", type(failure).__name__, exc_info=exc)
    message = failure.default_message if status_code >= 500 else str(failure)
    return error_response(status_code, failure.code, message)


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
    """Log unhandled failures and hide their details from clients."""
    _logger.error("Unhandled request exception", exc_info=exc)
    return error_response(500, "INTERNAL_ERROR", "Internal server error")


def configure_exception_handlers(
    app: FastAPI, *, error_statuses: Mapping[type[AppException], int]
) -> None:
    """Install the three error layers and request validation handling."""
    app.state.app_error_statuses = dict(error_statuses)
    app.add_exception_handler(AppException, handle_app_exception)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_exception)
    app.add_exception_handler(Exception, handle_unexpected_exception)
