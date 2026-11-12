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


class AuthUnavailableException(AppException):
    """Credentials cannot be checked because the database is unreachable."""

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
