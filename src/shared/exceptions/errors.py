"""Application failures that carry their own code, status and safe message."""

from collections.abc import Mapping
from typing import ClassVar


class AppException(Exception):
    """Carry a stable application code, HTTP status and safe public message."""

    code: ClassVar[str] = "INTERNAL_ERROR"
    status_code: ClassVar[int] = 500
    default_message: ClassVar[str] = "Internal server error"
    headers: ClassVar[Mapping[str, str] | None] = None

    def __init__(self, message: str | None = None) -> None:
        """Use the class's safe default unless public detail is supplied."""
        super().__init__(self.default_message if message is None else message)


class UploadLimitException(AppException):
    """An upload body or its archive exceeds a configured resource limit."""

    code = "UPLOAD_LIMIT_EXCEEDED"
    status_code = 413
    default_message = "Upload exceeds the configured limit"
