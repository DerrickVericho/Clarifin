"""Langfuse tracing: the client, traced spans, the log field and the lifespan."""

import asyncio
import json
import logging
from uuid import uuid4

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from pydantic import SecretStr
from starlette.types import Message, Receive, Scope, Send

from main import create_app
from report.errors import IssuerNotFoundException
from shared.config.settings import AppSettings, LangfuseSettings, Settings
from shared.middleware.logging_middleware import RequestLogMiddleware
from shared.resources import AppResources
from shared.telemetry.logging import JsonFormatter, trace_id_context
from shared.telemetry.tracing import Tracing, create_tracing, span


def tracing_with(exporter: InMemorySpanExporter) -> Tracing:
    """Build tracing that keeps spans in memory, under a key no other test shares."""
    settings = LangfuseSettings(
        langfuse_public_key=f"pk-lf-test-{uuid4().hex}",
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )
    tracing = create_tracing(settings, AppSettings(app_env="DEV"), exporter)
    assert tracing is not None
    return tracing


def finished(tracing: Tracing, exporter: InMemorySpanExporter) -> list[ReadableSpan]:
    """Send every buffered span to the exporter and return all it holds."""
    tracing.client.flush()
    return list(exporter.get_finished_spans())


def attribute(span: ReadableSpan, name: str) -> object:
    """Read one Langfuse attribute of a span, or None when it is absent."""
    return (span.attributes or {}).get(f"langfuse.observation.{name}")


def metadata(span: ReadableSpan, key: str) -> object:
    """Read one metadata value of a span; Langfuse stores each as JSON."""
    raw = attribute(span, f"metadata.{key}")
    return None if raw is None else json.loads(str(raw))


def test_no_keys_builds_no_client() -> None:
    assert create_tracing(LangfuseSettings(), AppSettings()) is None


def test_span_without_tracing_yields_none() -> None:
    with span(None, "report") as root:
        assert root is None


def test_span_records_a_span_with_input_and_metadata() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)

    with span(tracing, "report", input={"text": "bmri"}, metadata={"request_id": "r1"}):
        pass

    (recorded,) = finished(tracing, exporter)
    assert recorded.name == "report"
    assert metadata(recorded, "request_id") == "r1"
    assert "bmri" in str(attribute(recorded, "input"))
    assert (recorded.attributes or {}).get("langfuse.environment") == "dev"


def test_app_exception_marks_error_with_its_code_and_propagates() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)

    with pytest.raises(IssuerNotFoundException), span(tracing, "report"):
        raise IssuerNotFoundException()

    (recorded,) = finished(tracing, exporter)
    assert attribute(recorded, "level") == "ERROR"
    assert attribute(recorded, "status_message") == "ISSUER_NOT_FOUND"


def test_other_exception_marks_error_with_its_class_name_only() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)

    with pytest.raises(RuntimeError, match="secret detail"), span(tracing, "x"):
        raise RuntimeError("secret detail")

    (recorded,) = finished(tracing, exporter)
    assert attribute(recorded, "level") == "ERROR"
    assert attribute(recorded, "status_message") == "RuntimeError"
    # OpenTelemetry would otherwise export the message and stack trace itself.
    assert recorded.events == ()
    assert "secret detail" not in (recorded.status.description or "")


def log_line(message: str) -> dict[str, object]:
    """Format one log record the way the backend writes it."""
    record = logging.LogRecord(
        "clarifin.test", logging.INFO, __file__, 1, message, (), None
    )
    payload: dict[str, object] = json.loads(JsonFormatter().format(record))
    return payload


def test_log_lines_inside_a_traced_block_carry_its_trace_id() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)
    assert "trace_id" not in log_line("before")

    with span(tracing, "report") as root:
        assert root is not None
        inside = log_line("inside")

    assert inside["trace_id"] == root.trace_id


def test_the_trace_id_lasts_until_the_request_ends(
    caplog: pytest.LogCaptureFixture,
) -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)
    trace_ids: list[str] = []

    async def endpoint(scope: Scope, receive: Receive, send: Send) -> None:
        # An exception handler logs after the traced block has already ended.
        try:
            with span(tracing, "report") as root:
                assert root is not None
                trace_ids.append(root.trace_id)
                raise IssuerNotFoundException()
        except IssuerNotFoundException:
            logging.getLogger("clarifin.test").info("application_rejection")
        await send({"type": "http.response.start", "status": 404, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> Message:
        return {"type": "http.request", "body": b""}

    async def send(message: Message) -> None:
        pass

    async def scenario() -> None:
        scope: Scope = {
            "type": "http",
            "method": "POST",
            "path": "/v1/report",
            "headers": [],
            "client": None,
        }
        await RequestLogMiddleware(endpoint)(scope, receive, send)
        assert trace_id_context.get() is None

    caplog.handler.setFormatter(JsonFormatter())
    with caplog.at_level(logging.INFO):
        asyncio.run(scenario())

    lines = {line["event"]: line for line in map(json.loads, caplog.text.splitlines())}
    assert lines["application_rejection"]["trace_id"] == trace_ids[0]
    assert lines["request_completed"]["trace_id"] == trace_ids[0]


def test_lifespan_holds_tracing_and_shutdown_sends_the_last_spans() -> None:
    exporter = InMemorySpanExporter()
    tracing = tracing_with(exporter)
    app = create_app(Settings(), MeterProvider(), tracing)

    async def scenario() -> None:
        async with app.router.lifespan_context(app):
            resources = app.state.resources
            assert isinstance(resources, AppResources)
            assert resources.tracing is tracing
            with span(resources.tracing, "last"):
                pass
            assert exporter.get_finished_spans() == ()

    asyncio.run(scenario())

    assert [recorded.name for recorded in exporter.get_finished_spans()] == ["last"]
