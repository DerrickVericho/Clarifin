"""Run the folder watcher: `python -m extraction.watcher`."""

import asyncio
import logging
import sys

import httpx2

from extraction.watcher.folder import FolderWatcher
from shared.config.settings import AppSettings, IngestSettings, UploadSettings
from shared.exceptions.errors import AppException
from shared.telemetry.logging import configure_logging

# Named, not __name__: this module runs as __main__, and its events share one logger.
_logger = logging.getLogger("clarifin.watcher")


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
    except AppException as stopped:
        # Only the Watcher*Exception classes escape the loop; each names one status.
        _logger.error(
            "watcher_stopped",
            extra={
                "status_code": stopped.status_code,
                "error_code": stopped.code,
                "error_message": str(stopped),
            },
        )
        return 1
    except KeyboardInterrupt:
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
