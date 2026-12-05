"""Authentication and key-management failures."""

from types import MappingProxyType

from shared.exceptions.errors import AppException


class UnauthenticatedException(AppException):
    """The request carries no usable credential: missing, unknown, revoked or ambiguous."""

    code = "UNAUTHENTICATED"
    status_code = 401
    default_message = "Missing or invalid credentials"
    headers = MappingProxyType({"WWW-Authenticate": 'APIKey header="X-API-Key"'})


class ForbiddenException(AppException):
    """The caller is known but its role does not allow this action."""

    code = "FORBIDDEN"
    status_code = 403
    default_message = "This credential is not allowed to perform this action"


class CsrfRejectedException(AppException):
    """A cookie-authenticated write did not come from the app's own pages."""

    code = "CSRF_REJECTED"
    status_code = 403
    default_message = "Cross-site request refused"


class AuthUnavailableException(AppException):
    """Credentials cannot be checked because the database or Redis is unreachable."""

    code = "SERVICE_UNAVAILABLE"
    status_code = 503
    default_message = "Authentication is temporarily unavailable"


class InvalidApiKeyNameException(AppException):
    """An API key name is blank."""

    code = "INVALID_API_KEY_NAME"
    status_code = 400
    default_message = "API key name must not be blank"


class ApiKeyNameTakenException(AppException):
    """An API key with this name already exists, active or revoked."""

    code = "API_KEY_NAME_TAKEN"
    status_code = 409
    default_message = "An API key with this name already exists"


class ApiKeyNotFoundException(AppException):
    """No active API key has this name."""

    code = "API_KEY_NOT_FOUND"
    status_code = 404
    default_message = "No active API key has this name"


class InvalidEmailException(AppException):
    """An email address to allow is blank or has no `@`."""

    code = "INVALID_EMAIL"
    status_code = 400
    default_message = "Email address is not valid"


class UserEmailTakenException(AppException):
    """A user with this email already exists."""

    code = "USER_EMAIL_TAKEN"
    status_code = 409
    default_message = "A user with this email already exists"


class UserNotFoundException(AppException):
    """No user has this email."""

    code = "USER_NOT_FOUND"
    status_code = 404
    default_message = "No user has this email"


class LoginRejectedException(AppException):
    """Google sign-in was refused; the reason is logged, never shown to the browser."""

    code = "LOGIN_REJECTED"
    status_code = 401
    default_message = "Sign-in was refused"

    def __init__(self, reason: str) -> None:
        """Keep the machine-readable reason for the log, apart from the public message."""
        super().__init__()
        self.reason = reason
