"""Extraction failures in ingest-stage order, then the watcher's stop signal."""

from shared.exceptions.errors import AppException


class InvalidUploadRequestException(AppException):
    """The multipart request contains something other than one file field."""

    code = "INVALID_REQUEST"
    status_code = 400
    default_message = "Upload exactly one file under the file field"


class ArchiveException(AppException):
    """An archive is corrupt, unsafe, or structurally invalid."""

    code = "INVALID_ARCHIVE"
    status_code = 400
    default_message = "Invalid archive"


class MissingDEIException(AppException):
    """A package does not contain its required DEI file."""

    code = "MISSING_DEI"
    status_code = 400
    default_message = "Package does not contain 1000000.html"


class PackageException(AppException):
    """A package cannot be interpreted under the extraction contract."""

    code = "INVALID_FILING"
    status_code = 422
    default_message = "Invalid filing"


class FilingValidationException(PackageException):
    """Filing metadata or numeric content is invalid."""


class EntryPointException(PackageException):
    """Role filenames disagree or use an unverified entry point."""


class ConflictingFactException(PackageException):
    """Two occurrences of a fact disagree on their value."""


class RoleIdentityException(PackageException):
    """One role code has conflicting identities or no title."""


class IngestUnavailableException(AppException):
    """The ingest path cannot reach a required infrastructure resource."""

    code = "SERVICE_UNAVAILABLE"
    status_code = 503
    default_message = "Filing ingestion is temporarily unavailable"


class IngestFailedException(AppException):
    """The ingest path failed without committing a partial filing."""

    code = "INGEST_FAILED"
    status_code = 500
    default_message = "Filing ingestion failed; no partial filing was committed"


class WatcherStoppedException(AppException):
    """The API refused the watcher itself, so no file can be judged."""

    code = "WATCHER_STOPPED"
    default_message = "The API refused the watcher; check the URL and key"

    def __init__(self, answered_status: int) -> None:
        """Keep the status the API answered with, apart from the class's own."""
        super().__init__()
        self.answered_status = answered_status
