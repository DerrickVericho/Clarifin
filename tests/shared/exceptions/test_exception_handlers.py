"""Global HTTP responses for application, framework, and unexpected errors."""

import asyncio
import json
import logging

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from auth.errors import LoginRejectedException
from extraction.errors import (
    ArchiveException,
    ConflictingFactException,
    EntryPointException,
    FilingValidationException,
    IngestFailedException,
    IngestUnavailableException,
    InvalidUploadRequestException,
    MissingDEIException,
    PackageException,
    WatcherUnexpectedAnswerException,
)
from main import create_app
from shared.exceptions.errors import AppException, UploadLimitException
from shared.exceptions.exception_handlers import (
    configure_exception_handlers,
    handle_app_exception,
    handle_http_exception,
    handle_unexpected_exception,
    handle_validation_exception,
)
from tests.extraction.test_ingest import (
    HTTPResult,
    application,
    database,
    request,
    upload,
)


@pytest.mark.parametrize(
    "failure,status,code",
    [
        (InvalidUploadRequestException("extra field"), 400, "INVALID_REQUEST"),
        (UploadLimitException("too large"), 413, "UPLOAD_LIMIT_EXCEEDED"),
        (MissingDEIException("missing metadata"), 400, "MISSING_DEI"),
        (ArchiveException("unsafe path"), 400, "INVALID_ARCHIVE"),
        (FilingValidationException("invalid date"), 422, "INVALID_FILING"),
        (EntryPointException("invalid entry point"), 422, "INVALID_FILING"),
        (PackageException("invalid package"), 422, "INVALID_FILING"),
        (IngestUnavailableException(), 503, "SERVICE_UNAVAILABLE"),
        (IngestFailedException(), 500, "INGEST_FAILED"),
    ],
)
def test_extraction_errors_have_app_base_and_http_mapping(
    failure: AppException, status: int, code: str
) -> None:
    assert isinstance(failure, AppException)
    app = FastAPI()
    configure_exception_handlers(app)
    response = asyncio.run(
        handle_app_exception(Request({"type": "http", "app": app}), failure)
    )
    assert response.status_code == status
    assert json.loads(bytes(response.body)) == {
        "error": {
            "status_code": status,
            "code": code,
            "message": failure.default_message if status >= 500 else str(failure),
        }
    }


def test_shared_upload_limit_error_has_http_mapping() -> None:
    app = FastAPI()
    configure_exception_handlers(app)
    failure = UploadLimitException("Upload exceeds the request size limit")

    response = asyncio.run(
        handle_app_exception(Request({"type": "http", "app": app}), failure)
    )

    assert response.status_code == 413
    assert json.loads(bytes(response.body))["error"] == {
        "status_code": 413,
        "code": "UPLOAD_LIMIT_EXCEEDED",
        "message": "Upload exceeds the request size limit",
    }


def test_registered_handler_accepts_another_domain_error() -> None:
    class OtherDomainError(AppException):
        code = "OTHER_CONFLICT"
        status_code = 409
        default_message = "Another domain rejected this request"

    app = FastAPI()
    configure_exception_handlers(app)

    @app.get("/other")
    async def fail() -> None:
        """Raise a typed error from another domain."""
        raise OtherDomainError()

    result = asyncio.run(
        request(app, b"", content_type="", method="GET", path="/other")
    )
    assert result.status == 409
    assert json.loads(result.body) == {
        "error": {
            "status_code": 409,
            "code": "OTHER_CONFLICT",
            "message": "Another domain rejected this request",
        }
    }


def test_app_error_without_status_is_safe_500(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class UnclassifiedError(AppException):
        code = "UNCLASSIFIED"
        default_message = "Request failed"

    app = FastAPI()
    configure_exception_handlers(app)

    @app.get("/unclassified")
    async def fail() -> None:
        """Raise an error that declares no status of its own."""
        raise UnclassifiedError("private failure")

    result = asyncio.run(
        request(app, b"", content_type="", method="GET", path="/unclassified")
    )
    assert result.status == 500
    assert json.loads(result.body) == {
        "error": {
            "status_code": 500,
            "code": "UNCLASSIFIED",
            "message": "Request failed",
        }
    }
    assert "UnclassifiedError" in caplog.text
    assert b"private failure" not in result.body


def test_mapped_server_app_error_uses_safe_default_message() -> None:
    app = FastAPI()
    configure_exception_handlers(app)
    response = asyncio.run(
        handle_app_exception(
            Request({"type": "http", "app": app}),
            IngestFailedException("password=secret"),
        )
    )
    assert response.status_code == 500
    assert json.loads(bytes(response.body)) == {
        "error": {
            "status_code": 500,
            "code": "INGEST_FAILED",
            "message": "Filing ingestion failed; no partial filing was committed",
        }
    }


def test_production_app_registers_all_global_handlers() -> None:
    production_app = create_app()
    assert production_app.exception_handlers[AppException] is handle_app_exception
    assert (
        production_app.exception_handlers[StarletteHTTPException]
        is handle_http_exception
    )
    assert (
        production_app.exception_handlers[RequestValidationError]
        is handle_validation_exception
    )
    assert production_app.exception_handlers[Exception] is handle_unexpected_exception


def test_framework_http_errors_have_shared_shape_and_preserve_headers() -> None:
    app = FastAPI()
    configure_exception_handlers(app)

    not_found = asyncio.run(
        request(app, b"", content_type="", method="GET", path="/missing")
    )
    method_not_allowed = asyncio.run(
        request(app, b"", content_type="", method="POST", path="/docs")
    )
    assert not_found.status == 404
    assert json.loads(not_found.body)["error"]["code"] == "HTTP_404"
    assert method_not_allowed.status == 405
    assert json.loads(method_not_allowed.body)["error"]["code"] == "HTTP_405"

    exception = HTTPException(
        status_code=401,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )
    response = asyncio.run(handle_http_exception(Request({"type": "http"}), exception))
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert json.loads(bytes(response.body)) == {
        "error": {
            "status_code": 401,
            "code": "HTTP_401",
            "message": "Authentication required",
        }
    }

    internal = asyncio.run(
        handle_http_exception(
            Request({"type": "http"}),
            HTTPException(status_code=500, detail="database password"),
        )
    )
    assert b"password" not in bytes(internal.body)


def test_http_exception_at_500_is_logged_with_a_fixed_event_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR, logger="shared.exceptions.exception_handlers"):
        asyncio.run(
            handle_http_exception(
                Request({"type": "http"}), HTTPException(status_code=503)
            )
        )
        asyncio.run(
            handle_http_exception(
                Request({"type": "http"}), HTTPException(status_code=404)
            )
        )

    assert [record.msg for record in caplog.records] == ["http_exception_failure"]
    assert caplog.records[0].exc_info is not None


def test_request_validation_uses_shared_shape_without_echoing_input() -> None:
    async def scenario() -> HTTPResult:
        # Validation runs only after the caller is authenticated against the database.
        async with database() as pool:
            return await upload(application(pool), b"secret", field="wrong")

    result = asyncio.run(scenario())
    body = json.loads(result.body)
    assert result.status == 422
    assert body["error"]["status_code"] == 422
    assert body["error"]["code"] == "REQUEST_VALIDATION_ERROR"
    assert body["error"]["message"] == "Request validation failed"
    assert body["error"]["details"] == [
        {"field": "body.file", "message": "Field required"}
    ]
    assert b"secret" not in result.body


def test_malformed_multipart_uses_http_error_shape() -> None:
    app = create_app()

    result = asyncio.run(
        request(
            app,
            b"not a multipart body",
            content_type="multipart/form-data; boundary=missing",
        )
    )
    assert result.status == 400
    assert json.loads(result.body)["error"]["status_code"] == 400
    assert json.loads(result.body)["error"]["code"] == "HTTP_400"


def test_unexpected_exception_response_is_safe(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = FastAPI()
    configure_exception_handlers(app)

    @app.get("/broken")
    async def fail() -> None:
        """Raise an unclassified request failure."""
        raise RuntimeError("password=secret")

    result = asyncio.run(
        request(
            app,
            b"",
            content_type="",
            method="GET",
            path="/broken",
            raise_server_exceptions=False,
        )
    )
    assert result.status == 500
    assert json.loads(result.body) == {
        "error": {
            "status_code": 500,
            "code": "INTERNAL_ERROR",
            "message": "Internal server error",
        }
    }
    assert "password=secret" in caplog.text
    assert b"secret" not in result.body


@pytest.mark.parametrize("state", [None, "not resources"])
def test_upload_without_resources_uses_global_handler(state: object) -> None:
    app = create_app()
    app.state.resources = state

    result = asyncio.run(upload(app, b"unread package"))
    assert result.status == 503
    assert json.loads(result.body) == {
        "error": {
            "status_code": 503,
            "code": "SERVICE_UNAVAILABLE",
            "message": "Authentication is temporarily unavailable",
        }
    }


def test_application_rejection_is_logged_without_traceback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    failure = ConflictingFactException("Conflicting values for Assets in role 2100000")

    with caplog.at_level(logging.INFO, logger="shared.exceptions.exception_handlers"):
        response = asyncio.run(handle_app_exception(Request({"type": "http"}), failure))

    assert response.status_code == 422
    record = next(r for r in caplog.records if r.msg == "application_rejection")
    assert record.levelno == logging.INFO
    assert record.__dict__["error_code"] == "INVALID_FILING"
    assert record.__dict__["error_type"] == "ConflictingFactException"
    assert record.__dict__["error_message"] == str(failure)
    assert record.exc_info is None


def test_application_failure_is_logged_with_its_cause(
    caplog: pytest.LogCaptureFixture,
) -> None:
    try:
        try:
            raise KeyError("missing")
        except KeyError as exc:
            raise IngestFailedException() from exc
    except IngestFailedException as failure:
        response = asyncio.run(handle_app_exception(Request({"type": "http"}), failure))

    assert response.status_code == 500
    record = next(r for r in caplog.records if r.msg == "application_failure")
    assert record.levelno == logging.ERROR
    assert record.__dict__["error_code"] == "INGEST_FAILED"
    assert record.__dict__["error_type"] == "IngestFailedException"
    assert "KeyError: 'missing'" in caplog.text


def test_every_application_error_code_has_one_http_status() -> None:
    def descendants(base: type[AppException]) -> list[type[AppException]]:
        """List every subclass of one application error, recursively."""
        children = base.__subclasses__()
        return children + [grand for child in children for grand in descendants(child)]

    # Error classes defined inside tests are not part of the application.
    application_errors = [
        error
        for error in [AppException, *descendants(AppException)]
        if not error.__module__.rsplit(".", 1)[-1].startswith("test_")
    ]

    assert ConflictingFactException in application_errors
    assert UploadLimitException in application_errors
    assert LoginRejectedException in application_errors
    assert WatcherUnexpectedAnswerException in application_errors
    statuses: dict[str, set[int]] = {}
    for error in application_errors:
        statuses.setdefault(error.code, set()).add(error.status_code)
    assert {code: s for code, s in statuses.items() if len(s) > 1} == {}
