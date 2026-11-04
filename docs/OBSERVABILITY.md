# Observability

How the backend exposes what it is doing: logs and metrics now, traces once the LLM
agents exist. The collection stack (OTel Collector, Loki, Prometheus, Grafana) runs as a
separate Compose project; this document covers what the application emits and the
contract the stack relies on.

## Flow

```
LOGS     app ─stdout─► Docker json-file ─► OTel Collector ─► Loki       ─┐
METRICS  app OTel SDK ─OTLP/HTTP────────► OTel Collector ─► Prometheus ─┴─► Grafana
```

- **Fail-open.** The application never waits on observability. Logs go to stdout, and the
  SDK exports metrics from a background thread. A missing or failing collector costs
  telemetry, never requests.
- **Logs stay on stdout.** The application writes no log files and has no log exporter.
  Docker keeps the stream on disk until the Collector reads it, so a crash does not lose
  the lines written before it, and the same path captures Nginx and PostgreSQL. Log
  fields are described in `docs/API.md`.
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
`service.version` (`version` in `pyproject.toml`, overridable with `APP_VERSION`) and `deployment.environment.name` (`APP_ENV`).

## Lifecycle

`create_app` builds the meter provider and instruments FastAPI before the app starts,
because the instrumentation rewraps the middleware stack. There is no global meter
provider: it is passed explicitly, so each test owns its provider and reader. The
lifespan shuts the provider down after closing the database, which exports the last
partial interval. A hard kill loses at most one interval of metrics.

The SDK exports nothing until an instrument has recorded something. Health checks are not
measured, so after a start the backend sends its first metrics only after the first other
request; an idle backend with no `clarifin-backend` job in Prometheus is not a broken link.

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

## Rules for new metrics

- **Bounded attributes only.** Values come from a closed set: route, method, status code,
  or a small enum. Never a ticker, `filing_id`, `request_id`, hash, or error message; those belong
  in logs. Every distinct attribute combination is a separate time series.
- **Names and units follow the OpenTelemetry semantic conventions.** Domain metrics use
  the `clarifin.` prefix, durations are in seconds and sizes in bytes. Prometheus
  translates the names, for example `http.server.request.duration` becomes
  `http_server_request_duration_seconds`.
- **Do not duplicate an existing signal.** Prefer an attribute that HTTP metrics already
  carry, and leave per-stage timing to traces.
- **Instruments travel through `AppResources`**, created from the app's meter provider,
  and every metric has a test that reads it back through `InMemoryMetricReader`.

## Container logs

Every Compose service uses the `json-file` driver with `tag: "{{.Name}}"`, so each line
names its container, and rotates at 5 MB × 3 files. Recreating a container deletes its
log file, and rotation drops files the Collector has not read yet, so the Collector must
keep up and must persist its file offsets.

The tag is also the opt-in: the Collector ships only lines that carry it, and turns it into
the `service.name` resource attribute, which Loki indexes as the `service_name` label. A
container without the tag option is not collected.

Nginx writes its access log as one JSON object per request (`log_format json` in
`nginx/nginx.conf`): time, client address, method, `uri` without the query string, status,
sizes, `request_time`, upstream address, status and time, referer and user agent. Its
`request_id` is the backend's `X-Request-ID` response header, so a proxied request has the
same ID in the Nginx and backend logs; it is empty for responses not produced by the
backend. The Nginx error log has no JSON format in the open-source build and stays plain
text. PostgreSQL logs stay in its default plain-text format.

## Local stack

The `ClarifinObservability` folder, next to this repository, holds the Compose project. It
attaches to the `clarifin` network, so start this stack first, then that one, and set
`OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318` for the backend. Grafana is at
`http://127.0.0.1:3000`, and Prometheus at `http://127.0.0.1:9090`. Neither port is
published beyond localhost; on a server, reach them through an SSH tunnel.

### Grafana access

Login is required; anonymous access and sign-up are off, and passwords follow Grafana's
`password_policy` (12+ characters, mixed case, a digit and a symbol). The admin password
and the `secret_key` that encrypts stored secrets come from `secrets/grafana_admin_password`
and `secrets/grafana_secret_key` in the observability folder. Both files are gitignored;
on Linux they must be readable by Grafana's uid 472.

Grafana reads both values **only when it creates `grafana-data`**. Afterwards:

- Change the admin password with
  `docker compose exec -T grafana grafana cli admin reset-admin-password --password-from-stdin < secrets/grafana_admin_password`.
- Never change `secret_key` on an existing volume: secrets already encrypted with the old key
  become unreadable. With nothing to keep, delete the volume so Grafana starts fresh.

Other users are created by the admin in the UI, with the Viewer role: dashboards are
provisioned read-only from files, so editing happens in the JSON. Grafana cannot provision
users from files; once more than one person needs access, use SSO instead of local users.

### Log storage

Loki runs on `loki/config.yaml` and stores chunks, index and WAL on the `loki-data` volume.
Retention is time-based only: the compactor deletes data older than `retention_period`
(30 days), so disk use is roughly the daily ingest times that period. The default
ingestion limits stay in force so a runaway log loop is rejected instead of filling the disk.
Moving to object storage means appending a schema period that names `s3`; existing periods
are never edited.

The Collector also sends `docker_stats` metrics for every running container (for example
`container_memory_usage_total_bytes` with a `container_name` label) and exposes its own
metrics (`otelcol_*`) for Prometheus to scrape.

Grafana provisions the **Clarifin** dashboard from
`grafana/provisioning/dashboards/json/clarifin.json`: uploads by status, upload duration,
container CPU and memory, and failed requests from the logs. Two details matter when
writing queries:

- The app pushes every 60s, so the Prometheus datasource sets `timeInterval: 60s`;
  otherwise `$__rate_interval` holds one sample and `rate()` returns nothing.
- `increase()` misses the first request of a new series, because a counter's first sample
  is already 1. Each backend process has its own `instance`, so a series never resets;
  counts use `last_over_time(x[r]) - (x offset r or last_over_time(x[r]) * 0)` instead.

## Not yet

- PostgreSQL metrics (Collector `postgresql` receiver; needs a role with `pg_monitor`).
- Alerts.
- Traces: the same SDK with SQLAlchemy and HTTP-client instrumentation, `trace_id` and
  `span_id` added to the JSON log fields, all spans to Tempo and LLM spans to Langfuse.
