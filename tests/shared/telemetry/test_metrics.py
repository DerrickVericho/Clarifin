"""Metrics recorded by the application and exported to an OTLP collector."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import HistogramDataPoint, InMemoryMetricReader

from main import create_app
from shared.config.settings import AppSettings, Settings, TelemetrySettings
from shared.telemetry.metrics import create_meter_provider
from tests.extraction.test_ingest import (
    application,
    database,
    package_zip,
    request,
    upload,
)


@dataclass
class OTLPReceiver:
    """A local OTLP/HTTP endpoint that keeps every request it receives."""

    url: str
    requests: list[tuple[str, bytes]] = field(default_factory=list)


@pytest.fixture
def otlp_receiver() -> Iterator[OTLPReceiver]:
    """Serve a collector stand-in on a free local port for one test."""
    received: list[tuple[str, bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        """Record each export and acknowledge it."""

        def do_POST(self) -> None:
            """Keep the path and body, then answer an empty success."""
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-protobuf")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            """Keep test output free of access lines."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield OTLPReceiver(f"http://127.0.0.1:{server.server_port}", received)
    finally:
        server.shutdown()
        server.server_close()


def histogram_points(
    reader: InMemoryMetricReader, name: str
) -> list[HistogramDataPoint]:
    """Collect every histogram data point the reader holds for one metric."""
    data = reader.get_metrics_data()
    if data is None:
        return []

    return [
        point
        for resource in data.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
        if metric.name == name
        for point in metric.data.data_points
        if isinstance(point, HistogramDataPoint)
    ]


def test_filing_uploads_record_request_duration_by_route_and_status() -> None:
    reader = InMemoryMetricReader()

    async def scenario() -> None:
        async with database() as pool:
            app = application(
                pool, meter_provider=MeterProvider(metric_readers=[reader])
            )
            health = await request(
                app, b"", content_type="", method="GET", path="/health"
            )
            assert health.status == 200
            created = await upload(app, package_zip())
            assert created.status == 201, created.body
            assert (await upload(app, package_zip())).status == 200

    asyncio.run(scenario())

    durations = {
        (
            point.attributes["http.route"],
            point.attributes["http.response.status_code"],
            point.count,
        )
        for point in histogram_points(reader, "http.server.request.duration")
    }
    assert durations == {("/v1/filings", 201, 1), ("/v1/filings", 200, 1)}


def test_lifespan_shutdown_flushes_metrics_to_the_configured_collector(
    otlp_receiver: OTLPReceiver,
) -> None:
    settings = Settings(
        app=AppSettings(app_env="DEV"),
        telemetry=TelemetrySettings(otel_exporter_otlp_endpoint=otlp_receiver.url),
    )
    app = create_app(settings)

    async def scenario() -> None:
        async with app.router.lifespan_context(app):
            missing = await request(
                app, b"", content_type="", method="GET", path="/missing"
            )
            assert missing.status == 404
            # The periodic reader waits a full interval, so only shutdown can export.
            assert otlp_receiver.requests == []

    asyncio.run(scenario())

    [(path, body)] = otlp_receiver.requests
    assert path == "/v1/metrics"
    [resource_metrics] = ExportMetricsServiceRequest.FromString(body).resource_metrics
    attributes = {
        attribute.key: attribute.value.string_value
        for attribute in resource_metrics.resource.attributes
    }
    assert attributes["service.name"] == "clarifin-backend"
    assert attributes["service.version"] == app.version
    assert attributes["deployment.environment.name"] == "DEV"
    assert "http.server.request.duration" in {
        metric.name
        for scope in resource_metrics.scope_metrics
        for metric in scope.metrics
    }


def test_missing_endpoint_exports_nothing_even_when_the_sdk_variable_is_set(
    otlp_receiver: OTLPReceiver, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", otlp_receiver.url)
    provider = create_meter_provider(
        Settings(telemetry=TelemetrySettings(otel_exporter_otlp_endpoint=None)), "test"
    )

    provider.get_meter("test").create_counter("probe").add(1)
    provider.shutdown()

    assert otlp_receiver.requests == []
