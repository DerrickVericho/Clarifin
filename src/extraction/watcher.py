"""Upload ZIPs from one folder through the HTTP API.

Run `python -m extraction.watcher`.
"""

import asyncio
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx2
from pydantic import ValidationError

from extraction.errors import WatcherStoppedException
from extraction.records import FileStamp
from extraction.schemas import FailureNote, IngestResult
from extraction.utils import (
    Snapshot,
    log_retry,
    move_file,
    ready_files,
    stamp_file,
    stored_name,
    take_snapshot,
)
from shared.config.settings import AppSettings, IngestSettings, UploadSettings
from shared.exceptions.errors import UploadLimitException
from shared.exceptions.exception_handlers import ExceptionResponse
from shared.telemetry.logging import configure_logging

# Named, not __name__: this module runs as __main__, and its events share one logger.
_logger = logging.getLogger("clarifin.watcher")

STORED_STATUSES = (200, 201)
REJECTED_STATUSES = (400, 413, 422, 500)
RETRY_REASONS = {
    429: "rate_limited",
    502: "unavailable",
    503: "unavailable",
    504: "unavailable",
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
            self._reject(path, stamp, note)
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

        if status in STORED_STATUSES:
            try:
                result = IngestResult.model_validate_json(response.content)
            except ValidationError:
                raise WatcherStoppedException(status) from None

            self._store(path, stamp, status, result)
        elif status in REJECTED_STATUSES:
            try:
                error = ExceptionResponse.model_validate_json(response.content).error
                code: str | None = error.code
                message: str | None = error.message
            except ValidationError:
                code = message = None

            note = FailureNote(status_code=status, code=code, message=message)
            self._reject(path, stamp, note)
        elif status in RETRY_REASONS:
            log_retry(path, RETRY_REASONS[status])
        else:
            raise WatcherStoppedException(status)

    def _reject(self, path: Path, stamp: FileStamp, note: FailureNote) -> None:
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
                "status_code": status_code,
                "ticker": result.filing.ticker,
                "fiscal_year": result.filing.fiscal_year,
                "quarter": result.filing.quarter,
                "filing_id": result.filing_id,
            },
        )


def create_client(
    settings: IngestSettings, transport: httpx2.AsyncBaseTransport | None = None
) -> httpx2.AsyncClient:
    """Build the client that sends the API key to the configured address only."""
    return httpx2.AsyncClient(
        base_url=str(settings.ingest_api_url),
        headers={"X-API-Key": settings.ingest_api_key.get_secret_value()},
        timeout=300,
        trust_env=False,
        transport=transport,
    )


async def _serve(settings: IngestSettings, max_bytes: int) -> None:
    """Watch the configured folder and close the client when it ends."""
    async with create_client(settings) as client:
        watcher = FolderWatcher(
            client, settings.ingest_watch_dir, settings.ingest_poll_seconds, max_bytes
        )
        await watcher.watch()


def main() -> int:
    """Run the watcher and return a process exit code."""
    settings = IngestSettings()
    configure_logging(AppSettings().app_env)

    for name in ("httpx2", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    try:
        asyncio.run(_serve(settings, UploadSettings().upload_max_bytes))
    except WatcherStoppedException as stopped:
        _logger.error("watcher_stopped", extra={"status_code": stopped.answered_status})
        return 1
    except KeyboardInterrupt:
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
