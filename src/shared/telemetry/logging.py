"""JSON logging configuration and request-scoped correlation fields."""

from __future__ import annotations

import json
import logging
import logging.config
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)
client_ip_context: ContextVar[str | None] = ContextVar("client_ip", default=None)
trace_id_context: ContextVar[str | None] = ContextVar("trace_id", default=None)


class JsonFormatter(logging.Formatter):
    """Render each log record as one JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        """Include stable event, request, and optional HTTP and error fields."""
        fields: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "request_id": record.__dict__.get("request_id", request_id_context.get()),
            "client_ip": record.__dict__.get("client_ip", client_ip_context.get()),
        }

        for name in (
            "method",
            "path",
            "status_code",
            "duration_ms",
            "error_code",
            "error_type",
            "error_message",
            "principal",
            "role",
            "reason",
            "provider",
            "next_provider",
            "file",
            "ticker",
            "fiscal_year",
            "quarter",
            "filing_id",
        ):
            if name in record.__dict__:
                fields[name] = record.__dict__[name]

        trace_id = trace_id_context.get()
        if trace_id is not None:
            fields["trace_id"] = trace_id

        if record.exc_info:
            fields["exception"] = self.formatException(record.exc_info)

        return json.dumps(fields, ensure_ascii=False)


def configure_logging(environment: str) -> None:
    """Send JSON logs to stdout with environment-specific verbosity."""
    if environment not in ("DEV", "PROD"):
        raise ValueError("APP_ENV must be DEV or PROD")

    level = logging.DEBUG if environment == "DEV" else logging.INFO

    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "json": {"()": JsonFormatter},
            },
            "handlers": {
                "stdout": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": "json",
                },
            },
            "root": {
                "handlers": ["stdout"],
                "level": level,
            },
            "loggers": {
                "uvicorn.error": {
                    "handlers": ["stdout"],
                    "level": level,
                    "propagate": False,
                },
            },
        }
    )

    logging.getLogger("uvicorn.access").disabled = True
