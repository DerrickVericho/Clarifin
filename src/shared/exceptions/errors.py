"""Application failures independent of HTTP transport."""

from typing import ClassVar


class AppException(Exception):
    """Carry a stable application code and safe public message."""

    code: ClassVar[str] = "INTERNAL_ERROR"
    default_message: ClassVar[str] = "Internal server error"

    def __init__(self, message: str | None = None) -> None:
        """Use the class's safe default unless public detail is supplied."""
        super().__init__(self.default_message if message is None else message)


class UploadBodyLimitException(AppException):
    """A request body exceeds the configured upload ceiling."""

    code = "UPLOAD_LIMIT_EXCEEDED"
    default_message = "Upload exceeds the request size limit"
