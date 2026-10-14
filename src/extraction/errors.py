"""Specific failures for untrusted packages."""

from shared.exceptions.errors import AppException


class InvalidUploadRequestException(AppException):
    """The multipart request contains something other than one file field."""

    code = "INVALID_REQUEST"
    default_message = "Upload exactly one file under the file field"


class PackageException(AppException):
    """A package cannot be interpreted under the extraction contract."""

    code = "INVALID_FILING"
    default_message = "Invalid filing"


class ValidationException(PackageException):
    """An archive is corrupt, unsafe, or structurally invalid."""

    code = "INVALID_ARCHIVE"
    default_message = "Invalid archive"


class UploadLimitException(ValidationException):
    """An upload exceeds a configured resource limit."""

    code = "UPLOAD_LIMIT_EXCEEDED"
    default_message = "Upload exceeds the configured limit"


class MissingDEIException(ValidationException):
    """A package does not contain its required DEI file."""

    code = "MISSING_DEI"
    default_message = "Package does not contain its required DEI file"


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
    default_message = "Filing ingestion is temporarily unavailable"


class IngestFailedException(AppException):
    """The ingest path failed without committing a partial filing."""

    code = "INGEST_FAILED"
    default_message = "Filing ingestion failed; no partial filing was committed"


EXTRACTION_ERROR_STATUSES: dict[type[AppException], int] = {
    InvalidUploadRequestException: 400,
    PackageException: 422,
    ValidationException: 400,
    UploadLimitException: 413,
    IngestUnavailableException: 503,
    IngestFailedException: 500,
}
