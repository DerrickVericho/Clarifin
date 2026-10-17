"""HTTP statuses for stable application error codes."""

APP_ERROR_STATUSES: dict[str, int] = {
    "INVALID_REQUEST": 400,
    "INVALID_FILING": 422,
    "INVALID_ARCHIVE": 400,
    "UPLOAD_LIMIT_EXCEEDED": 413,
    "MISSING_DEI": 400,
    "SERVICE_UNAVAILABLE": 503,
    "INGEST_FAILED": 500,
}
