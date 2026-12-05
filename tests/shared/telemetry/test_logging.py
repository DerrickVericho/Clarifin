"""Structured request logging and correlation at the ASGI boundary."""

import asyncio
import json
import logging
from collections.abc import Iterator
from io import StringIO

import pytest
from starlette.types import Message, Receive, Scope, Send

from shared.middleware.logging_middleware import RequestLogMiddleware
from shared.middleware.upload_body_limit import (
    MULTIPART_OVERHEAD_BYTES,
    UploadBodyLimitMiddleware,
)
from shared.telemetry.logging import JsonFormatter, configure_logging


def test_json_formatter_includes_context_and_safe_exception() -> None:
    """Keep diagnostic fields structured without logging a request body."""
    formatter = JsonFormatter()
    record = logging.LogRecord(
        "clarifin.test", logging.ERROR, __file__, 1, "failed", (), None
    )
    record.request_id = "request-123"
    record.client_ip = "127.0.0.1"
    record.method = "POST"
    record.path = "/filings"
    record.status_code = 500
    record.duration_ms = 12.5
    payload = json.loads(formatter.format(record))
    assert payload["event"] == "failed"
    assert payload["request_id"] == "request-123"
    assert payload["client_ip"] == "127.0.0.1"
    assert payload["status_code"] == 500
    assert payload["duration_ms"] == 12.5
    assert "body" not in payload


def test_logging_configuration_uses_json_stdout_in_both_environments(
    monkeypatch,
) -> None:
    """Select DEBUG for development and INFO for production without changing format."""
    stream = StringIO()
    monkeypatch.setattr("sys.stdout", stream)
    root = logging.getLogger()
    old_handlers = root.handlers[:]
    old_level = root.level
    uvicorn_error = logging.getLogger("uvicorn.error")
    old_uvicorn_handlers = uvicorn_error.handlers[:]
    old_uvicorn_level = uvicorn_error.level
    old_uvicorn_propagate = uvicorn_error.propagate
    uvicorn_access = logging.getLogger("uvicorn.access")
    old_access_disabled = uvicorn_access.disabled
    logger = logging.getLogger("clarifin.test")
    try:
        with pytest.raises(ValueError, match="APP_ENV"):
            configure_logging("invalid")
        configure_logging("DEV")
        assert root.level == logging.DEBUG
        logger.debug("dev_event")
        configure_logging("PROD")
        assert root.level == logging.INFO
        logger.debug("hidden_event")
        logger.info("prod_event")
        uvicorn_error.debug("hidden_server_event")
        uvicorn_error.info("server_event")
        uvicorn_access.info("hidden_access_event")
        events = [json.loads(line)["event"] for line in stream.getvalue().splitlines()]
        assert events == ["dev_event", "prod_event", "server_event"]
    finally:
        root.handlers = old_handlers
        root.setLevel(old_level)
        uvicorn_error.handlers = old_uvicorn_handlers
        uvicorn_error.setLevel(old_uvicorn_level)
        uvicorn_error.propagate = old_uvicorn_propagate
        uvicorn_access.disabled = old_access_disabled


def test_request_middleware_returns_id_and_logs_response() -> None:
    """Correlate a request, response header, and completed event."""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("clarifin.requests")
    old_handlers = logger.handlers[:]
    old_level = logger.level
    old_propagate = logger.propagate
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    sent: list[Message] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        """Emit a minimal successful HTTP response."""
        logger.info("inside_request")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive() -> Message:
        """Provide an empty request body."""
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        """Capture response messages."""
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/health",
        "headers": [(b"X-Request-ID", b"request-123")],
        "client": ("127.0.0.1", 1000),
    }
    try:
        asyncio.run(RequestLogMiddleware(downstream)(scope, receive, send))
        headers = dict(sent[0]["headers"])
        assert headers[b"x-request-id"] == b"request-123"
        logger.info("outside_request")
        inside, payload, outside = [
            json.loads(line) for line in stream.getvalue().splitlines()
        ]
        assert inside["request_id"] == payload["request_id"]
        assert inside["client_ip"] == payload["client_ip"]
        assert payload["event"] == "request_completed"
        assert payload["request_id"] == "request-123"
        assert payload["client_ip"] == "127.0.0.1"
        assert payload["method"] == "GET"
        assert payload["path"] == "/health"
        assert payload["status_code"] == 200
        assert outside["request_id"] is None
        assert outside["client_ip"] is None
    finally:
        logger.handlers = old_handlers
        logger.setLevel(old_level)
        logger.propagate = old_propagate


def test_outer_logger_captures_rejected_upload_and_replaces_unsafe_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Log body-limit rejection before routing and sanitize an unsafe request ID."""
    sent: list[Message] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        """Reject unexpected entry into the endpoint."""
        raise RuntimeError("Oversized upload reached the endpoint")

    async def receive() -> Message:
        """Provide a body larger than the multipart request ceiling."""
        return {"type": "http.request", "body": b"x" * (64 * 1024 + 2)}

    async def send(message: Message) -> None:
        """Collect the rejection response."""
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/filings",
        "headers": [(b"x-request-id", b"unsafe\nvalue")],
        "client": ("192.0.2.1", 1000),
    }
    boundary = RequestLogMiddleware(
        UploadBodyLimitMiddleware(
            downstream, path="/filings", max_bytes=1 + MULTIPART_OVERHEAD_BYTES
        )
    )
    with caplog.at_level(logging.INFO, logger="clarifin.requests"):
        asyncio.run(boundary(scope, receive, send))
    assert sent[0]["status"] == 413
    response_id = dict(sent[0]["headers"])[b"x-request-id"]
    assert response_id != b"unsafe\nvalue"
    assert len(response_id) == 32
    record = next(
        record for record in caplog.records if record.msg == "request_completed"
    )
    assert record.__dict__["status_code"] == 413
    assert record.__dict__["path"] == "/filings"


@pytest.fixture
def request_log() -> Iterator[StringIO]:
    """Capture the request logger as rendered JSON lines."""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("clarifin.requests")
    old_handlers, old_level, old_propagate = (
        logger.handlers[:],
        logger.level,
        logger.propagate,
    )
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        yield stream
    finally:
        logger.handlers = old_handlers
        logger.setLevel(old_level)
        logger.propagate = old_propagate


def unexpected_failure_scope() -> Scope:
    """Build a request scope carrying a client-supplied request ID."""
    return {
        "type": "http",
        "method": "GET",
        "path": "/broken",
        "headers": [(b"x-request-id", b"request-500")],
        "client": ("127.0.0.1", 1000),
    }


async def empty_body() -> Message:
    """Provide an empty request body."""
    return {"type": "http.request", "body": b"", "more_body": False}


def test_unexpected_exception_is_logged_and_answered_inside_request_context(
    request_log: StringIO,
) -> None:
    """Correlate an unhandled failure with its request and its safe response."""
    sent: list[Message] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        """Fail before any response starts."""
        raise RuntimeError("password=secret")

    async def send(message: Message) -> None:
        """Capture response messages."""
        sent.append(message)

    asyncio.run(
        RequestLogMiddleware(downstream)(unexpected_failure_scope(), empty_body, send)
    )

    assert sent[0]["status"] == 500
    assert dict(sent[0]["headers"])[b"x-request-id"] == b"request-500"
    assert json.loads(sent[1]["body"]) == {
        "error": {
            "status_code": 500,
            "code": "INTERNAL_ERROR",
            "message": "Internal server error",
        }
    }
    assert b"secret" not in sent[1]["body"]
    failure, completed = [
        json.loads(line) for line in request_log.getvalue().splitlines()
    ]
    assert failure["event"] == "unhandled_request_exception"
    assert failure["request_id"] == "request-500"
    assert "password=secret" in failure["exception"]
    assert completed["event"] == "request_completed"
    assert completed["status_code"] == 500


def test_unexpected_exception_after_response_start_is_logged_and_reraised(
    request_log: StringIO,
) -> None:
    """Keep the failure correlated when a second response can no longer be sent."""
    sent: list[Message] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        """Fail after the response headers were sent."""
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("stream broke")

    async def send(message: Message) -> None:
        """Capture response messages."""
        sent.append(message)

    with pytest.raises(RuntimeError, match="stream broke"):
        asyncio.run(
            RequestLogMiddleware(downstream)(
                unexpected_failure_scope(), empty_body, send
            )
        )

    assert len(sent) == 1
    failure, completed = [
        json.loads(line) for line in request_log.getvalue().splitlines()
    ]
    assert failure["event"] == "unhandled_request_exception"
    assert failure["request_id"] == "request-500"
    assert completed["status_code"] == 500


def test_json_formatter_includes_application_error_fields() -> None:
    """Keep error classification queryable as structured fields."""
    record = logging.LogRecord(
        "clarifin.test", logging.INFO, __file__, 1, "application_rejection", (), None
    )
    record.error_code = "INVALID_FILING"
    record.error_type = "ConflictingFactException"
    record.error_message = "Conflicting values for Assets in role 2100000"

    payload = json.loads(JsonFormatter().format(record))

    assert payload["error_code"] == "INVALID_FILING"
    assert payload["error_type"] == "ConflictingFactException"
    assert payload["error_message"] == "Conflicting values for Assets in role 2100000"


def test_json_formatter_includes_watcher_fields() -> None:
    """Keep the folder watcher's file and filing fields in the payload."""
    record = logging.LogRecord(
        "clarifin.test", logging.INFO, __file__, 1, "watcher_uploaded", (), None
    )
    record.file = "a.zip"
    record.ticker = "AAAA"
    record.fiscal_year = 2024
    record.quarter = 4
    record.filing_id = 7

    payload = json.loads(JsonFormatter().format(record))

    assert payload["file"] == "a.zip"
    assert payload["ticker"] == "AAAA"
    assert payload["fiscal_year"] == 2024
    assert payload["quarter"] == 4
    assert payload["filing_id"] == 7
