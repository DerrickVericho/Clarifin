# Observability

What Clarifin emits for monitoring: logs and metrics now, traces once the LLM agents
exist. This is a contract for whatever collects it. The collection stack (OTel Collector,
Loki, Prometheus, Grafana) is the `ClarifinObservability` repo; how it stores and shows
this output is documented there.

## Outputs

```
LOGS     every container ─stdout─► Docker json-file   (one JSON object per line)
METRICS  backend OTel SDK ─OTLP/HTTP push─► <OTEL_EXPORTER_OTLP_ENDPOINT>/v1/metrics
```

- **Fail-open.** The application never waits on observability. Logs go to stdout, and the
  SDK exports metrics from a background thread. A missing or failing collector costs
  telemetry, never requests.
- **Logs stay on stdout.** The application writes no log files and has no log exporter.
  Docker keeps the stream on disk until a collector reads it, so a crash does not lose
  the lines written before it.
- **Records that must not be lost are not logs.** Business and audit records belong in
  PostgreSQL, in the same transaction as the action they describe.

## Configuration

| Variable | Effect |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP/HTTP base URL, for example `http://otel-collector:4318`. Metrics go to `<url>/v1/metrics`. Unset or empty means no exporter is created. |
| `OTEL_METRIC_EXPORT_INTERVAL` | Export interval in milliseconds, read by the SDK (default 60000). |
| `OTEL_SEMCONV_STABILITY_OPT_IN` | Defaults to `http` (stable HTTP metric names). Set explicitly only to override. |

The endpoint is read through `TelemetrySettings`, like every other setting, so a value
in `.env` takes effect even though the SDK itself reads only the process environment.

Every metric carries the resource attributes `service.name=clarifin-backend`,
`service.version` (`version` in `pyproject.toml`, overridable with `APP_VERSION`) and
`deployment.environment.name` (`APP_ENV`).

## Lifecycle

`create_app` builds the meter provider and instruments FastAPI before the app starts,
because the instrumentation rewraps the middleware stack. There is no global meter
provider: it is passed explicitly, so each test owns its provider and reader. The
lifespan shuts the provider down after closing the database, which exports the last
partial interval. A hard kill loses at most one interval of metrics.

The SDK exports nothing until an instrument has recorded something. Health checks are not
measured, so after a start the backend sends its first metrics only after the first other
request; an idle backend with no `clarifin-backend` series is not a broken link.

Code lives in `src/shared/telemetry/`: `logging.py` for the JSON log format and request
correlation, `metrics.py` for the meter provider and HTTP instrumentation.

## Metrics

| Metric | Type | Attributes | Recorded |
|---|---|---|---|
| `http.server.request.duration` | Histogram, `s` | `http.route`, `http.request.method`, `http.response.status_code`, `url.scheme`, `network.protocol.version` | Every request except `/health` and `/health/db` |
| `http.server.active_requests` | UpDownCounter | `http.request.method`, `url.scheme` | Every request except the health checks |
| `http.server.request.body.size`, `http.server.response.body.size` | Histogram, `By` | As `http.server.request.duration` | When the message declares `Content-Length` |

The status code of `POST /v1/filings` already separates the outcomes: 201 new filing,
200 duplicate, 4xx rejected upload, 503 unavailable infrastructure, 500 bug. There is
therefore no separate outcome counter; the `error_code` of a failure is in the logs.

Health checks are excluded because Docker calls them every few seconds and they would
dominate the request metrics.

What a consumer needs to know when querying:

- Points arrive every 60s by default, so a `rate()` window needs at least two intervals.
- Each process exports its own series under its own `instance`, which starts at the
  process's first recorded request and never resets. The first sample of a counter is
  therefore already 1.
- Prometheus translates the names, for example `http.server.request.duration` becomes
  `http_server_request_duration_seconds`.

## Rules for new metrics

- **Bounded attributes only.** Values come from a closed set: route, method, status code,
  or a small enum. Never a ticker, `filing_id`, `request_id`, hash, or error message; those belong
  in logs. Every distinct attribute combination is a separate time series.
- **Names and units follow the OpenTelemetry semantic conventions.** Domain metrics use
  the `clarifin.` prefix, durations are in seconds and sizes in bytes.
- **Do not duplicate an existing signal.** Prefer an attribute that HTTP metrics already
  carry, and leave per-stage timing to traces.
- **Instruments travel through `AppResources`**, created from the app's meter provider,
  and every metric has a test that reads it back through `InMemoryMetricReader`.

## Logs

Every Compose service uses the `json-file` driver with `tag: "{{.Name}}"` and rotates at
5 MB × 3 files. The tag names the container on every line; the observability stack
collects only tagged containers and uses the tag as the service name, so a new service
needs the same logging options. Rotation drops files a collector has not read yet, and
recreating a container deletes its log file.

| Container | Format |
|---|---|
| backend | One JSON object per line; fields in `docs/API.md` |
| nginx | Access log: one JSON object per request (below). Error log: plain text, since the open-source build has no JSON format |
| db | PostgreSQL's default plain text |

The Nginx access log (`log_format json` in `nginx/nginx.conf`) has: time, client address,
method, `uri` without the query string, status, sizes, `request_time`, upstream address,
status and time, referer and user agent. Its `request_id` is the backend's `X-Request-ID`
response header, so a proxied request has the same ID in the Nginx and backend logs; it is
empty for responses not produced by the backend.

## Database statistics

The observability stack reads PostgreSQL statistics through its own role,
`postgres_exporter`, with `pg_monitor`: no access to table data, at most 3 connections. The
role is created by that repo, not by a migration, and disappears when the database volume
is recreated.

## Collecting locally

Start this stack first (it creates the `clarifin` network), then the
`ClarifinObservability` stack next to this repository, and set
`OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318` for the backend.

## Not yet

- Traces: the same SDK with SQLAlchemy and HTTP-client instrumentation, `trace_id` and
  `span_id` added to the JSON log fields, all spans to Tempo and LLM spans to Langfuse.
