"""Poll one folder, upload its finished ZIPs and file them by the answer."""

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx2
from pydantic import ValidationError

from extraction.errors import (
    WatcherForbiddenException,
    WatcherNotFoundException,
    WatcherUnauthenticatedException,
    WatcherUnexpectedAnswerException,
)
from extraction.records import FileStamp
from extraction.schemas import FailureNote, IngestResult
from extraction.watcher.files import (
    Snapshot,
    log_retry,
    move_file,
    ready_files,
    stamp_file,
    stored_name,
    take_snapshot,
)
from shared.exceptions.errors import AppException, UploadLimitException
from shared.exceptions.exception_handlers import ExceptionResponse

# Named, not __name__: every watcher module logs its events to one logger.
_logger = logging.getLogger("clarifin.watcher")

# Every status POST /v1/filings answers, by what the watcher does with the file.
# Stored: moved to done/.
STORED_REASONS = {
    200: "duplicate",  # the same contents were already stored
    201: "ingested",  # a new filing was stored
}

# Rejected: moved to failed/ with a note; sending it again cannot help.
REJECTED_REASONS = {
    400: "invalid_upload",  # INVALID_REQUEST, INVALID_ARCHIVE or MISSING_DEI
    413: "too_large",  # UPLOAD_LIMIT_EXCEEDED
    422: "invalid_filing",  # INVALID_FILING or REQUEST_VALIDATION_ERROR
    500: "ingest_failed",  # INGEST_FAILED or INTERNAL_ERROR
}

# Retried: left in place for the next poll; the cause is passing.
RETRY_REASONS = {
    429: "rate_limited",  # over the proxy's rate limit
    502: "bad_gateway",  # the proxy reached no backend
    503: "unavailable",  # the database or temporary storage is unavailable
    504: "gateway_timeout",  # the backend outlasted the proxy's timeout
}

# Stopped: the watcher itself is refused, so no file can be judged.
STOP_EXCEPTIONS: dict[int, type[AppException]] = {
    401: WatcherUnauthenticatedException,
    403: WatcherForbiddenException,
    404: WatcherNotFoundException,
}


class FolderWatcher:
    """Upload the finished ZIPs of one folder and file them by the answer."""

    def __init__(
        self,
        client: httpx2.AsyncClient,
        folder: Path,
        poll_seconds: int,
        max_bytes: int,
    ) -> None:
        """Keep the client and limits for every poll."""
        self.client = client
        self.folder = folder
        self.poll_seconds = poll_seconds
        self.max_bytes = max_bytes
        self.previous: Snapshot = {}

    async def watch(self) -> None:
        """Poll the folder until the API refuses the watcher."""
        while True:
            await self.run_pass()
            await asyncio.sleep(self.poll_seconds)

    async def run_pass(self) -> None:
        """Upload every ready file once and remember the snapshot taken."""
        current = take_snapshot(self.folder)

        for path in ready_files(self.previous, current):
            await self.process_file(path, current[path])

        self.previous = current

    async def process_file(self, path: Path, stamp: FileStamp) -> None:
        """Upload one ZIP and file it by the answer, unless it changed since listed."""
        try:
            size = path.stat().st_size
        except OSError:
            log_retry(path, "file_locked")
            return

        if size > self.max_bytes:
            note = FailureNote(
                status_code=None,
                code=UploadLimitException.code,
                message=UploadLimitException.default_message,
            )
            self._reject(
                path, stamp, note, REJECTED_REASONS[UploadLimitException.status_code]
            )
            return

        try:
            content = path.read_bytes()
            changed = stamp_file(path) != stamp
        except OSError:
            log_retry(path, "file_locked")
            return

        if changed:
            log_retry(path, "changed")
            return

        try:
            response = await self.client.post(
                "v1/filings", files={"file": (path.name, content)}
            )
        except httpx2.TransportError:
            log_retry(path, "connection")
            return

        self._apply_answer(path, stamp, response)

    def _apply_answer(
        self, path: Path, stamp: FileStamp, response: httpx2.Response
    ) -> None:
        """File the ZIP by the API's answer, or stop when no file can be judged."""
        status = response.status_code

        if status in STORED_REASONS:
            try:
                result = IngestResult.model_validate_json(response.content)
            except ValidationError:
                raise WatcherUnexpectedAnswerException(
                    f"The API answered {status} without a filing result"
                ) from None

            self._store(path, stamp, status, result)
        elif status in REJECTED_REASONS:
            try:
                error = ExceptionResponse.model_validate_json(response.content).error
                code: str | None = error.code
                message: str | None = error.message
            except ValidationError:
                code = message = None

            note = FailureNote(status_code=status, code=code, message=message)
            self._reject(path, stamp, note, REJECTED_REASONS[status])
        elif status in RETRY_REASONS:
            log_retry(path, RETRY_REASONS[status])
        elif status in STOP_EXCEPTIONS:
            raise STOP_EXCEPTIONS[status]()
        else:
            raise WatcherUnexpectedAnswerException(f"The API answered {status}")

    def _reject(
        self, path: Path, stamp: FileStamp, note: FailureNote, reason: str
    ) -> None:
        """Move the file to the failed folder and write its note."""
        moved_at = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        target = path.parent / "failed" / f"{moved_at}_{path.name}"

        if not move_file(path, stamp, target):
            return

        try:
            target.with_name(target.name + ".json").write_text(
                note.model_dump_json(), encoding="utf-8"
            )
        except OSError:
            pass  # the file is filed; the log below still carries the reason

        _logger.warning(
            "watcher_rejected",
            extra={
                "file": path.name,
                "reason": reason,
                "status_code": note.status_code,
                "error_code": note.code,
                "error_message": note.message,
            },
        )

    def _store(
        self, path: Path, stamp: FileStamp, status_code: int, result: IngestResult
    ) -> None:
        """Move the file to the done folder under the name of its filing."""
        if not move_file(path, stamp, path.parent / "done" / stored_name(result)):
            return

        _logger.info(
            "watcher_uploaded",
            extra={
                "file": path.name,
                "reason": STORED_REASONS[status_code],
                "status_code": status_code,
                "ticker": result.filing.ticker,
                "fiscal_year": result.filing.fiscal_year,
                "quarter": result.filing.quarter,
                "filing_id": result.filing_id,
            },
        )
