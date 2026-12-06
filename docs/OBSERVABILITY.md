# Observability

What Clarifin as a whole emits for monitoring, and how it reaches the collection stack: logs and metrics now, traces once the LLM agents exist. This is the contract for whatever collects it. The collection stack (OTel Collector, Loki, Prometheus, Grafana) is the `ClarifinObservability` repo; how it stores and shows this output is documented there. The backend's own events, fields, metrics and their configuration are specified with the backend rules.

## Outputs

```
LOGS     every container ─stdout─► Docker json-file ─► OTel Collector ─► Loki
METRICS  backend OTel SDK ─OTLP/HTTP push─► <OTEL_EXPORTER_OTLP_ENDPOINT>/v1/metrics ─► Prometheus
         host, PostgreSQL ─► exporters ─scrape─► Prometheus
ERRORS   frontend (browser and Next.js server) ─► Sentry
```

- **Fail-open.** The application never waits on observability. Logs go to stdout, and the SDK exports metrics from a background thread. A missing or failing collector costs telemetry, never requests.
- **Logs stay on stdout.** The application writes no log files and has no log exporter. Docker keeps the stream on disk until a collector reads it, so a crash does not lose the lines written before it.
- **Records that must not be lost are not logs.** Business and audit records belong in PostgreSQL, in the same transaction as the action they describe.

## Sources

| Source | Logs | Metrics |
|---|---|---|
| Backend API | JSON, one event per line | HTTP server metrics over OTLP |
| Folder watcher | JSON, same format as the API | None |
| Nginx | Access log as JSON, error log as plain text | None |
| PostgreSQL | Plain text | Statistics through `postgres-exporter` |
| Redis | Plain text | None |
| Frontend | The Next.js server's plain text | None; errors go to Sentry |
| Host | — | CPU, memory, filesystems, network through `node-exporter`; per-container usage from the Docker API |

## Container logs

Every Compose service of the app, the backend's and the frontend's, uses the `json-file` driver with `tag: "{{.Name}}"` and rotates at 5 MB × 3 files. The tag names the container on every line; the observability stack collects only tagged containers and uses the tag as the service name, so a new service needs the same logging options. Rotation drops files a collector has not read yet, and recreating a container deletes its log file.

## Nginx access log

The Nginx access log (`log_format json` in `nginx/nginx.conf`) has: time, client address, method, `uri` without the query string, status, sizes, `request_time`, upstream address, status and time, referer and user agent. Its `request_id` is the backend's `X-Request-ID` response header, so a proxied request has the same ID in the Nginx and backend logs; it is empty for responses not produced by the backend. The Nginx access log records neither `X-API-Key` nor `Authorization`.

## Database statistics

The observability stack reads PostgreSQL statistics through its own role, `postgres_exporter`, with `pg_monitor`: no access to table data, at most 3 connections. The role is created by that repo, not by a migration, and disappears when the database volume is recreated.

## Collecting locally

Start this stack first (it creates the `clarifin` network), then the `ClarifinObservability` stack next to this repository, and set `OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318` for the backend.

## Not yet

- Traces: the same SDK with SQLAlchemy and HTTP-client instrumentation, `trace_id` and `span_id` added to the JSON log fields, all spans to Tempo and LLM spans to Langfuse.
