"""Report failures."""

from shared.exceptions.errors import AppException


class FrameworkException(AppException):
    """A mapping or framework file cannot be read, validated or combined."""

    code = "INVALID_FRAMEWORK"
    status_code = 500
    default_message = "Invalid metric framework"
