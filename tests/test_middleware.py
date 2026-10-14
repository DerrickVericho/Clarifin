"""Standalone request boundary and shared exception-response checks."""

import asyncio
import json

from fastapi import FastAPI
from starlette.types import Message, Receive, Scope, Send

from extraction.errors import ValidationException
from extraction.middleware import UploadBodyLimitMiddleware
from extraction.validation import UploadLimits
from shared.exceptions.exception_handlers import error_response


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
    app.state.upload_limits = UploadLimits()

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

    middleware = UploadBodyLimitMiddleware(downstream)
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/filings",
        "app": app,
    }
    asyncio.run(middleware(scope, receive, send))
