"""File helpers for the folder watcher."""

import logging
import re
from pathlib import Path

from extraction.records import FileStamp
from extraction.schemas import IngestResult

# Named, not __name__: the watcher runs as __main__, and its events share one logger.
_logger = logging.getLogger("clarifin.watcher")

Snapshot = dict[Path, FileStamp]


def stamp_file(path: Path) -> FileStamp:
    """Stamp one file as it is now."""
    stat = path.stat()

    return FileStamp(size=stat.st_size, modified_ns=stat.st_mtime_ns)


def take_snapshot(folder: Path) -> Snapshot:
    """Stamp every ZIP file directly inside the folder."""
    snapshot: Snapshot = {}

    for path in folder.iterdir():
        if path.suffix.lower() != ".zip":
            continue

        try:
            if not path.is_file():
                continue
            snapshot[path] = stamp_file(path)
        except OSError:
            continue

    return snapshot


def ready_files(previous: Snapshot, current: Snapshot) -> list[Path]:
    """List non-empty files unchanged since the previous snapshot, oldest first."""
    ready = [
        path
        for path, stamp in current.items()
        if stamp.size > 0 and previous.get(path) == stamp
    ]

    return sorted(ready, key=lambda path: current[path].modified_ns)


def stored_name(result: IngestResult) -> str:
    """Name a stored ZIP after its filing, safe for untrusted filing text."""
    ticker = re.sub(r"[^A-Za-z0-9]", "_", result.filing.ticker)

    return (
        f"{ticker}_{result.filing.fiscal_year}_Q{result.filing.quarter}"
        f"_{result.source_sha256[:12]}.zip"
    )


def log_retry(path: Path, reason: str) -> None:
    """Log that the file stays for the next poll."""
    _logger.warning("watcher_retry", extra={"file": path.name, "reason": reason})


def move_file(path: Path, stamp: FileStamp, target: Path) -> bool:
    """Move the file if it is still the one listed, else leave it for the next poll."""
    try:
        target.parent.mkdir(exist_ok=True)

        if stamp_file(path) != stamp:
            log_retry(path, "changed")
            return False

        path.replace(target)
    except OSError:
        log_retry(path, "file_locked")
        return False

    return True
