# Telemetry

How the backend's processes, the API and the folder watcher, write logs and metrics: their configuration, exactly what they output, and the rules code follows when it adds a log event or a metric. Every event, field and metric here is a contract with the observability stack's queries and dashboards; changing one updates this document in the same commit.

## 1. Configuration

| Variable | Read by | Effect |
|---|---|---|
| `APP_ENV` | `AppSettings` | `DEV` logs from DEBUG, `PROD` from INFO; any other value refuses to start. Both use the same JSON fields. Also the metrics' `deployment.environment.name` |
| `APP_VERSION` | `AppSettings` | The metrics' `service.version`; defaults to `version` in `pyproject.toml` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `TelemetrySettings` | OTLP/HTTP base URL, for example `http://otel-collector:4318`. Metrics go to `<url>/v1/metrics`. Unset or empty means no exporter is created |
| `OTEL_METRIC_EXPORT_INTERVAL` | The OpenTelemetry SDK | Export interval in milliseconds (default 60000) |
| `OTEL_SEMCONV_STABILITY_OPT_IN` | The FastAPI instrumentation | Defaults to `http` (stable HTTP metric names). Set explicitly only to override |

The endpoint is read through `TelemetrySettings`, like every other setting, so a value in `.env` takes effect even though the SDK itself reads only the process environment. Compose passes an unset variable through as an empty string, which also means "not configured".

## 2. Logs

### 2.1. Setup

`configure_logging(app_env)` installs one handler on the root logger: stdout, formatted by `JsonFormatter`. Uvicorn's error logger goes through the same handler, and Uvicorn's access log is disabled because `request_completed` replaces it. The API calls it at the start of its lifespan; the watcher calls it in `main()` and lowers its HTTP client's own loggers to WARNING. Nothing writes a log file, and there is no log exporter: Docker keeps stdout until the collector reads it.

### 2.2. Record format

Every line is one JSON object. These fields are always present:

| Field | Value |
|---|---|
| `timestamp` | When the record was created, ISO 8601 in UTC |
| `level` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `logger` | The logger's name: a module path such as `auth.router`, or a fixed stream name (`clarifin.requests`, `clarifin.watcher`) |
| `event` | The event name, for example `request_completed` |
| `request_id`, `client_ip` | The current request's, or `null` outside a request |

These fields appear only when the event sets them: `method`, `path`, `status_code`, `duration_ms`, `error_code`, `error_type`, `error_message`, `principal`, `role`, `reason`, `file`, `ticker`, `fiscal_year`, `quarter`, `filing_id`. A record logged with an exception adds `exception`, the formatted traceback with its chained causes. Any other field passed to a logger is dropped by the formatter.

### 2.3. Request correlation

`RequestLogMiddleware`, the outermost middleware, gives every HTTP request an ID and stores it with the client address in context variables, so every record logged while the request runs carries both. A client-supplied `X-Request-ID` is kept only when it is 1–64 ASCII letters, digits, dots, underscores or hyphens; otherwise the server generates one. The response always carries `X-Request-ID`, and Nginx writes the same value into its access log. `client_ip` is the ASGI connection's address, which is the caller only because Uvicorn trusts the proxy's `X-Forwarded-For` (see [OPERATIONS.md](../OPERATIONS.md#proxy-and-networks)).

### 2.4. API events

| Event | Level | Fields | When |
|---|---|---|---|
| `request_completed` | INFO, ERROR at 500+ | `method`, `path`, `status_code`, `duration_ms` (milliseconds) | Once per HTTP request, including health checks. Request bodies and query strings are never logged |
| `request_authenticated` | INFO | `principal` (the key's name, or the email behind a session), `role` | Once per authenticated request. The key itself is never logged |
| `login_succeeded` | INFO | `principal`, `role` | A Google sign-in started a session |
| `login_rejected` | WARNING | `reason`: `email_unverified`, `sub_mismatch`, `disabled`, `signup_conflict` or `google_error` | A Google sign-in was refused. Failed logins live only in these logs |
| `logout` | INFO | — | A session was ended by its owner |
| `application_rejection` | INFO | `error_code`, `error_type`, `error_message` | An application error below 500 was turned into a response; no traceback |
| `application_failure` | ERROR | `error_code`, `error_type`, `exception` | An application error at 500+ was turned into a response; the public message stays generic |
| `http_exception_failure` | ERROR | `exception` | A framework HTTP error at 500+ was turned into a response |
| `unhandled_request_exception` | ERROR | `exception` | An exception no handler classified; logged by the request middleware while the request context is active, so it carries `request_id` |
| `role_parse_failed` | WARNING | `exception` | One role file of a filing could not be parsed; the filing is stored with a warning naming the role |
| `ingest_cancellation_failed` | ERROR | `exception` | A cancelled upload's background archive or XML work failed while it was being waited for |

### 2.5. Folder watcher events

On the host its lines go to its own terminal; as the Compose service `watcher` they go to the container logs like the backend's. It uses the same format and `APP_ENV` levels as the API, records no metrics, and never logs the API key. Every event below has `logger` set to `clarifin.watcher`, whichever module emits it. Each `reason` stands for one status; the full table is in [INGEST.md](../extraction/INGEST.md#2-folder-watcher).

| Event | Level | Fields | When |
|---|---|---|---|
| `watcher_uploaded` | INFO | `file`, `reason` (`ingested` for 201, `duplicate` for 200), `status_code`, `ticker`, `fiscal_year`, `quarter`, `filing_id` | A file was moved to `done/` |
| `watcher_rejected` | WARNING | `file`, `reason` (`invalid_upload` 400, `too_large` 413, `invalid_filing` 422, `ingest_failed` 500), `status_code`, `error_code`, `error_message` | A file was moved to `failed/` |
| `watcher_retry` | WARNING | `file`, `reason` (`rate_limited` 429, `bad_gateway` 502, `unavailable` 503, `gateway_timeout` 504, or without an answer `connection`, `file_locked` or `changed`) | A file was left for the next poll. `changed` means it changed since it was listed |
| `watcher_stopped` | ERROR | `status_code`, `error_code`, `error_message` of the stop exception (`WATCHER_UNAUTHENTICATED` 401, `WATCHER_FORBIDDEN` 403, `WATCHER_API_NOT_FOUND` 404, `WATCHER_UNEXPECTED_ANSWER` 502, whose message names the status the API answered) | Just before a non-zero exit |

## 3. Metrics

### 3.1. Setup and lifecycle

`create_app` builds the meter provider with `create_meter_provider` and instruments FastAPI with `instrument_app` before the app starts, because the instrumentation rewraps the middleware stack. There is no global meter provider: it is passed explicitly, so each test owns its provider and reader. The SDK exports from a background thread, so a missing or failing collector costs metrics, never requests. The lifespan shuts the provider down after closing the database, which exports the last partial interval; a hard kill loses at most one interval.

The SDK exports nothing until an instrument has recorded something. Health checks are not measured, so after a start the backend sends its first metrics only after the first other request; an idle backend with no `clarifin-backend` series is not a broken link.

Every metric carries the resource attributes `service.name=clarifin-backend`, `service.version` and `deployment.environment.name`.

### 3.2. Output

| Metric | Type | Attributes | Recorded |
|---|---|---|---|
| `http.server.request.duration` | Histogram, `s` | `http.route`, `http.request.method`, `http.response.status_code`, `url.scheme`, `network.protocol.version` | Every request except `/health` and `/health/db` |
| `http.server.active_requests` | UpDownCounter | `http.request.method`, `url.scheme` | Every request except the health checks |
| `http.server.request.body.size`, `http.server.response.body.size` | Histogram, `By` | As `http.server.request.duration` | When the message declares `Content-Length` |

The status code of `POST /v1/filings` already separates the outcomes: 201 new filing, 200 duplicate, 4xx rejected upload, 503 unavailable infrastructure, 500 bug. There is therefore no separate outcome counter; the `error_code` of a failure is in the logs. Health checks are excluded because Docker calls them every few seconds and they would dominate the request metrics.

What a consumer needs to know when querying:

- Points arrive every 60s by default, so a `rate()` window needs at least two intervals.
- Each process exports its own series under its own `instance`, which starts at the process's first recorded request and never resets. The first sample of a counter is therefore already 1.
- Prometheus translates the names, for example `http.server.request.duration` becomes `http_server_request_duration_seconds`.

## 4. Rules for code

**Logs**

1. **Get a logger with `logging.getLogger(__name__)`.** A fixed `clarifin.<stream>` name is used only for a stream that consumers filter on as one, whichever module emits it (today `clarifin.requests` and `clarifin.watcher`).
2. **The event is a fixed `snake_case` name,** never formatted text. Variable data goes in `extra` fields, so the event can be counted and filtered.
3. **A new field is added to `JsonFormatter`'s list** and to this document, or the formatter drops it silently.
4. **Pick the level by who must act:** DEBUG for detail, INFO for an expected outcome (including an anticipated rejection), WARNING for something refused or deferred that may need a look, ERROR for a failure someone must fix. ERROR records carry the exception.
5. **Log an application error only where it is turned into a response or an exit code,** never before raising it.
6. **Never log a secret, its digest, a request body, a query string or uploaded content.** A person appears only as the `principal` of their own request.
7. **Records that must not be lost are not logs.** Business and audit records go to PostgreSQL in the same transaction as the action.

**Metrics**

1. **Bounded attributes only.** Values come from a closed set: route, method, status code, or a small enum. Never a ticker, `filing_id`, `request_id`, hash, or error message; those belong in logs. Every distinct attribute combination is a separate time series.
2. **Names and units follow the OpenTelemetry semantic conventions.** Domain metrics use the `clarifin.` prefix, durations are in seconds and sizes in bytes.
3. **Do not duplicate an existing signal.** Prefer an attribute that HTTP metrics already carry, and leave per-stage timing to traces.
4. **Instruments travel through `AppResources`**, created from the app's meter provider, never from a global one.
5. **Every metric has a test** that reads it back through `InMemoryMetricReader`.
