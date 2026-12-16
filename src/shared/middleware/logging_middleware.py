"""ASGI request correlation, completion logging and the unhandled-error boundary."""

from __future__ import annotations

import logging
import re
from time import perf_counter
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from shared.exceptions.exception_handlers import error_response
from shared.telemetry.logging import (
    client_ip_context,
    request_id_context,
    trace_id_context,
)

_REQUEST_ID_PATTERN = re.compile(rb"[A-Za-z0-9._-]{1,64}")
_logger = logging.getLogger("clarifin.requests")


class RequestLogMiddleware:
    """Attach request identity to logs and responses, and answer unhandled failures."""

    def __init__(self, app: ASGIApp) -> None:
        """Keep the downstream ASGI application."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Log one completion event for each HTTP request."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        supplied = next(
            (
                value
                for name, value in scope["headers"]
                if name.lower() == b"x-request-id"
            ),
            b"",
        )
        request_id = (
            supplied.decode("ascii")
            if _REQUEST_ID_PATTERN.fullmatch(supplied)
            else uuid4().hex
        )
        client = scope.get("client")
        client_ip = client[0] if client is not None else None
        request_token = request_id_context.set(request_id)
        client_token = client_ip_context.set(client_ip)
        trace_token = trace_id_context.set(None)
        started = perf_counter()
        status_code: int | None = None

        async def send_with_request_id(message: Message) -> None:
            """Capture response status and add the correlation header."""
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            # Starlette's own fallback runs outside this middleware, after the
            # request context is reset, so unhandled failures are answered here.
            _logger.exception("unhandled_request_exception")
            if status_code is not None:
                status_code = 500
                raise
            await error_response(500, "INTERNAL_ERROR", "Internal server error")(
                scope, receive, send_with_request_id
            )
        finally:
            level = (
                logging.ERROR
                if status_code is not None and status_code >= 500
                else logging.INFO
            )
            _logger.log(
                level,
                "request_completed",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status_code": status_code,
                    "duration_ms": round((perf_counter() - started) * 1000, 3),
                },
            )
            request_id_context.reset(request_token)
            client_ip_context.reset(client_token)
            trace_id_context.reset(trace_token)
