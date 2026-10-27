"""Standalone request boundary and shared exception-response checks."""

import asyncio
import json
import logging

import pytest
from fastapi import FastAPI
from starlette.types import Message, Receive, Scope, Send

from extraction.errors import ValidationException
from shared.exceptions.exception_handlers import error_response
from shared.middleware.upload_body_limit import UploadBodyLimitMiddleware


def test_error_response_preserves_http_contract() -> None:
    failure = ValidationException("Invalid package")
    response = error_response(400, failure.code, str(failure))
    assert response.status_code == 400
    assert response.media_type == "application/json"
    assert json.loads(bytes(response.body)) == {
        "error": {
            "status_code": 400,
            "code": "INVALID_ARCHIVE",
            "message": "Invalid package",
        }
    }


def test_disconnected_upload_does_not_call_endpoint() -> None:
    app = FastAPI()
    app.state.upload_body_max_bytes = 1

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        """Fail if an abandoned upload reaches the downstream app.

        Args:
            scope: Request scope.
            receive: Request message receiver.
            send: Response message sender.
        Raises:
            RuntimeError: The disconnected request was forwarded.
        """
        raise RuntimeError("Disconnected request reached the endpoint")

    async def receive() -> Message:
        """Report an upload client disconnect.

        Returns:
            Disconnect event.
        """
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        """Fail if a response is sent to the disconnected client.

        Args:
            message: Outgoing event.
        Raises:
            RuntimeError: A response was attempted after disconnect.
        """
        raise RuntimeError("Response sent after disconnect")

    middleware = UploadBodyLimitMiddleware(downstream, path="/documents")
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/documents",
        "app": app,
    }
    asyncio.run(middleware(scope, receive, send))


def test_configured_upload_endpoint_rejects_oversized_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = FastAPI()
    app.state.upload_body_max_bytes = 3
    sent: list[Message] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        """Reject an oversized body reaching the endpoint."""
        raise RuntimeError("Oversized request reached the endpoint")

    async def receive() -> Message:
        """Supply a request larger than the configured ceiling."""
        return {"type": "http.request", "body": b"abcd"}

    async def send(message: Message) -> None:
        """Collect the ASGI error response."""
        sent.append(message)

    middleware = UploadBodyLimitMiddleware(downstream, path="/documents")
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/documents",
        "app": app,
    }
    with caplog.at_level(logging.INFO, logger="shared.exceptions.exception_handlers"):
        asyncio.run(middleware(scope, receive, send))

    assert sent[0]["status"] == 413
    assert json.loads(sent[1]["body"]) == {
        "error": {
            "status_code": 413,
            "code": "UPLOAD_LIMIT_EXCEEDED",
            "message": "Upload exceeds the request size limit",
        }
    }
    record = next(r for r in caplog.records if r.msg == "application_rejection")
    assert record.__dict__["error_code"] == "UPLOAD_LIMIT_EXCEEDED"
