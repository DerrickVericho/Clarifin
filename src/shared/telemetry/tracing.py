"""Langfuse tracing: the client, traced spans and the LangChain callbacks that feed them."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass

from langchain_core.callbacks import BaseCallbackHandler
from langfuse import Langfuse
from langfuse._client.span import LangfuseObservationWrapper
from langfuse.langchain import CallbackHandler
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter

from shared.config.settings import AppSettings, LangfuseSettings
from shared.exceptions.errors import AppException
from shared.telemetry.logging import trace_id_context


@dataclass(frozen=True)
class Tracing:
    """A Langfuse client and the public key its LangChain handlers find it by."""

    client: Langfuse
    public_key: str


def create_tracing(
    settings: LangfuseSettings,
    app: AppSettings,
    span_exporter: SpanExporter | None = None,
) -> Tracing | None:
    """Build the Langfuse client on its own tracer provider, or nothing without keys."""
    if settings.langfuse_public_key is None or settings.langfuse_secret_key is None:
        return None

    # Never the global provider, so HTTP and database spans stay out of Langfuse.
    client = Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=str(settings.langfuse_base_url).rstrip("/"),
        environment=app.app_env.lower(),
        release=app.app_version,
        tracer_provider=TracerProvider(),
        span_exporter=span_exporter,
    )
    return Tracing(client, settings.langfuse_public_key)


@contextmanager
def span(
    tracing: Tracing | None,
    name: str,
    *,
    input: object = None,
    metadata: Mapping[str, str] | None = None,
) -> Iterator[LangfuseObservationWrapper | None]:
    """Run the block inside a span marked ERROR when it raises, or untraced without tracing."""
    if tracing is None:
        yield None
        return

    failure: Exception | None = None
    with tracing.client.start_as_current_observation(
        as_type="span", name=name, input=input, metadata=metadata
    ) as observation:
        # Not reset here: the request's error line is logged after this block, and
        # RequestLogMiddleware clears it when the request ends.
        trace_id_context.set(observation.trace_id)
        try:
            yield observation
        except Exception as error:  # noqa: BLE001 - re-raised below, outside the span
            # The code or class name only: an exception's text may hold request data.
            observation.update(
                level="ERROR",
                status_message=error.code
                if isinstance(error, AppException)
                else type(error).__name__,
            )
            failure = error

    # Raised outside the span, or OpenTelemetry would export its text and stack trace.
    if failure is not None:
        raise failure


def langchain_callbacks(tracing: Tracing | None) -> list[BaseCallbackHandler]:
    """Return the handler that records LangChain calls in the current trace, if tracing is on."""
    if tracing is None:
        return []

    return [CallbackHandler(public_key=tracing.public_key)]
