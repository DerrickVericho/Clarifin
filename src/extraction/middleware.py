"""Request-body limits enforced before multipart parsing."""

from tempfile import SpooledTemporaryFile
from typing import cast

from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from extraction.errors import UploadLimitException
from extraction.validation import UploadLimits
from shared.exceptions.exception_handlers import error_response


class UploadBodyLimitMiddleware:
    """Bound the whole multipart body before FastAPI starts parsing it."""

    def __init__(self, app: ASGIApp) -> None:
        """Retain the downstream ASGI application."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Spool a bounded upload body, including requests without Content-Length."""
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
                    failure = UploadLimitException(
                        "Upload exceeds the request size limit"
                    )
                    await error_response(413, failure.code, str(failure))(
                        scope, receive, send
                    )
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
