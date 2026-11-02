"""OpenTelemetry metrics: the meter provider and HTTP instrumentation."""

from __future__ import annotations

import os

from fastapi import FastAPI
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from shared.config.settings import Settings

SERVICE_NAME = "clarifin-backend"

# Health checks run every few seconds and would drown the request metrics.
EXCLUDED_URLS = "health"


def create_meter_provider(settings: Settings, version: str) -> MeterProvider:
    """Build a meter provider that exports over OTLP/HTTP only when an endpoint is set."""
    readers: list[MetricReader] = []
    endpoint = settings.telemetry.otel_exporter_otlp_endpoint
    if endpoint is not None:
        # An explicit URL, so a value read from `.env` wins over the SDK's own env lookup.
        exporter = OTLPMetricExporter(endpoint=f"{endpoint.rstrip('/')}/v1/metrics")
        readers.append(PeriodicExportingMetricReader(exporter))

    resource = Resource.create(
        {
            "service.name": SERVICE_NAME,
            "service.version": version,
            "deployment.environment.name": settings.app.app_env,
        }
    )

    return MeterProvider(resource=resource, metric_readers=readers)


def instrument_app(app: FastAPI, meter_provider: MeterProvider) -> None:
    """Record HTTP server metrics for every route except the health checks."""
    # The instrumentation reads this opt-in only from the environment, once per process;
    # "http" selects the stable names (`http.server.request.duration`, in seconds).
    os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")

    FastAPIInstrumentor.instrument_app(
        app, meter_provider=meter_provider, excluded_urls=EXCLUDED_URLS
    )
