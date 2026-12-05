"""Extraction failures in ingest-stage order, then the answers that stop the watcher."""

from shared.exceptions.errors import AppException


## Extraction Exceptions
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


## Watcher Exceptions 
class WatcherUnauthenticatedException(AppException):
    """The API answered 401: the watcher's key is missing or revoked."""

    code = "WATCHER_UNAUTHENTICATED"
    status_code = 401
    default_message = "The API refused the watcher's key; issue a new one"


class WatcherForbiddenException(AppException):
    """The API answered 403: the watcher's key lacks the uploader role."""

    code = "WATCHER_FORBIDDEN"
    status_code = 403
    default_message = "The watcher's key lacks the uploader role"


class WatcherNotFoundException(AppException):
    """The API answered 404: the configured URL does not lead to the upload endpoint."""

    code = "WATCHER_API_NOT_FOUND"
    status_code = 404
    default_message = "The upload endpoint was not found; check INGEST_API_URL"


class WatcherUnexpectedAnswerException(AppException):
    """The API answered a status or body the watcher cannot judge a file by."""

    code = "WATCHER_UNEXPECTED_ANSWER"
    status_code = 502
    default_message = "The API answered in a way the watcher cannot judge"
