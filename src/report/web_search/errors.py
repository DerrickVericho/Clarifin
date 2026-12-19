"""Web search failures, with a stable code and a safe message."""

from shared.exceptions.errors import AppException


class WebSearchUnavailableException(AppException):
    """The search vendor is not configured, unreachable or answered unusably."""

    code = "WEB_SEARCH_UNAVAILABLE"
    status_code = 503
    default_message = "Web search is unavailable"
