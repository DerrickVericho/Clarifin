"""Report request failures, each with a stable code and a safe message."""

from shared.exceptions.errors import AppException


class NotAReportRequestException(AppException):
    """The text does not ask for a company report."""

    code = "NOT_A_REPORT_REQUEST"
    status_code = 422
    default_message = "The text does not ask for a company report"


class IssuerNotFoundException(AppException):
    """No stored issuer matches the requested company."""

    code = "ISSUER_NOT_FOUND"
    status_code = 404
    default_message = "No uploaded filing matches this company; upload its filing first"


class AmbiguousIssuerException(AppException):
    """Several stored issuers match and none can be chosen with confidence."""

    code = "AMBIGUOUS_ISSUER"
    status_code = 409
    default_message = "Several issuers match; name the company more precisely"


class NoAnnualFilingException(AppException):
    """The issuer has no annual filing to anchor a span of years on."""

    code = "NO_ANNUAL_FILING"
    status_code = 422
    default_message = "The issuer has no annual filing yet; give an explicit year range"


class LLMUnavailableException(AppException):
    """The language model is unreachable or answered unusably."""

    code = "LLM_UNAVAILABLE"
    status_code = 503
    default_message = "The language model is unavailable"


class ReportUnavailableException(AppException):
    """The report path cannot reach a required infrastructure resource."""

    code = "SERVICE_UNAVAILABLE"
    status_code = 503
    default_message = "Report generation is temporarily unavailable"
