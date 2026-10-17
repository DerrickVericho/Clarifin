"""Request-body limits enforced before multipart parsing."""

from tempfile import SpooledTemporaryFile
from typing import cast

from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from shared.exceptions.error_statuses import APP_ERROR_STATUSES
from shared.exceptions.errors import UploadBodyLimitException
from shared.exceptions.exception_handlers import error_response

MULTIPART_OVERHEAD_BYTES = 64 * 1024


class UploadBodyLimitMiddleware:
    """Bound the body of a configured upload endpoint before parsing it."""

    def __init__(self, app: ASGIApp, *, path: str, method: str = "POST") -> None:
        """Keep the downstream app and the endpoint to protect."""
        self.app = app
        self.path = path.rstrip("/")
        self.method = method

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Spool a bounded upload body, including requests without Content-Length."""
        if (
            scope["type"] != "http"
            or scope["method"] != self.method
            or scope["path"].rstrip("/") != self.path
        ):
            await self.app(scope, receive, send)
            return
        maximum = cast(int, scope["app"].state.upload_body_max_bytes)
        size = 0
        with SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as body:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > maximum:
                    failure = UploadBodyLimitException()
                    await error_response(
                        APP_ERROR_STATUSES[failure.code], failure.code, str(failure)
                    )(scope, receive, send)
                    return
                await run_in_threadpool(body.write, chunk)
                if not message.get("more_body", False):
                    break
            await run_in_threadpool(body.seek, 0)

            async def replay() -> Message:
                """Replay the bounded body to multipart parsing."""
                data = await run_in_threadpool(body.read, 64 * 1024)
                return {
                    "type": "http.request",
                    "body": data,
                    "more_body": body.tell() < size,
                }

            await self.app(scope, replay, send)
