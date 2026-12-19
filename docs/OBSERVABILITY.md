# Observability

What Clarifin emits for monitoring: logs, metrics, and traces of the language-model and web-search work behind a report. This is a contract for whatever collects it. The collection stack (OTel Collector, Loki, Prometheus, Grafana) is the `ClarifinObservability` repo; how it stores and shows this output is documented there.

## Outputs

```
LOGS     every container ─stdout─► Docker json-file   (one JSON object per line)
METRICS  backend OTel SDK ─OTLP/HTTP push─► <OTEL_EXPORTER_OTLP_ENDPOINT>/v1/metrics
TRACES   backend Langfuse SDK ─OTLP/HTTP push─► <LANGFUSE_BASE_URL>   (report requests only)
```

- **Fail-open.** The application never waits on observability. Logs go to stdout, and the SDKs export metrics and traces from background threads. A missing or failing collector or Langfuse costs telemetry, never requests.
- **Logs stay on stdout.** The application writes no log files and has no log exporter. Docker keeps the stream on disk until a collector reads it, so a crash does not lose the lines written before it.
- **Records that must not be lost are not logs.** Business and audit records belong in PostgreSQL, in the same transaction as the action they describe.

## Configuration

| Variable | Effect |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP/HTTP base URL, for example `http://otel-collector:4318`. Metrics go to `<url>/v1/metrics`. Unset or empty means no exporter is created. |
| `OTEL_METRIC_EXPORT_INTERVAL` | Export interval in milliseconds, read by the SDK (default 60000). |
| `OTEL_SEMCONV_STABILITY_OPT_IN` | Defaults to `http` (stable HTTP metric names). Set explicitly only to override. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | A Langfuse project API key, in `.env`. Both empty means no trace client is created; one without the other stops the app at start-up. The key needs only the `Application` permission: it sends traces and cannot read them. |
| `LANGFUSE_BASE_URL` | The Langfuse server the key belongs to, in `.env`: a Cloud region or a self-hosted instance. Empty means `https://cloud.langfuse.com`, the EU region. |

The endpoint is read through `TelemetrySettings` and the Langfuse values through `LangfuseSettings`, like every other setting, so a value in `.env` takes effect even though the SDKs themselves read only the process environment.

Every metric carries the resource attributes `service.name=clarifin-backend`, `service.version` (`version` in `pyproject.toml`, overridable with `APP_VERSION`) and `deployment.environment.name` (`APP_ENV`).

## Lifecycle

`create_app` builds the meter provider and instruments FastAPI before the app starts, because the instrumentation rewraps the middleware stack. There is no global meter provider: it is passed explicitly, so each test owns its provider and reader. The lifespan shuts the provider down after closing the database, which exports the last partial interval. A hard kill loses at most one interval of metrics.

The SDK exports nothing until an instrument has recorded something. Health checks are not measured, so after a start the backend sends its first metrics only after the first other request; an idle backend with no `clarifin-backend` series is not a broken link.

The Langfuse client is built in the same place, on its own tracer provider that is never set as the global one, and the lifespan shuts it down last, which sends the spans still buffered. A hard kill loses the spans of the last few seconds.

Code lives in `src/shared/telemetry/`: `logging.py` for the JSON log format and request correlation, `metrics.py` for the meter provider and HTTP instrumentation, `tracing.py` for the Langfuse client, traced spans and the LangChain callbacks.

## Metrics

| Metric | Type | Attributes | Recorded |
|---|---|---|---|
| `http.server.request.duration` | Histogram, `s` | `http.route`, `http.request.method`, `http.response.status_code`, `url.scheme`, `network.protocol.version` | Every request except the `/health` routes |
| `http.server.active_requests` | UpDownCounter | `http.request.method`, `url.scheme` | Every request except the health checks |
| `http.server.request.body.size`, `http.server.response.body.size` | Histogram, `By` | As `http.server.request.duration` | When the message declares `Content-Length` |

The status code of `POST /v1/filings` already separates the outcomes: 201 new filing, 200 duplicate, 4xx rejected upload, 503 unavailable infrastructure, 500 bug. There is therefore no separate outcome counter; the `error_code` of a failure is in the logs.

Health checks are excluded because Docker calls them every few seconds and they would dominate the request metrics.

What a consumer needs to know when querying:

- Points arrive every 60s by default, so a `rate()` window needs at least two intervals.
- Each process exports its own series under its own `instance`, which starts at the process's first recorded request and never resets. The first sample of a counter is therefore already 1.
- Prometheus translates the names, for example `http.server.request.duration` becomes `http_server_request_duration_seconds`.

## Rules for new metrics

- **Bounded attributes only.** Values come from a closed set: route, method, status code, or a small enum. Never a ticker, `filing_id`, `request_id`, hash, or error message; those belong in logs. Every distinct attribute combination is a separate time series.
- **Names and units follow the OpenTelemetry semantic conventions.** Domain metrics use the `clarifin.` prefix, durations are in seconds and sizes in bytes.
- **Do not duplicate an existing signal.** Prefer an attribute that HTTP metrics already carry, and leave per-stage timing to traces.
- **Instruments travel through `AppResources`**, created from the app's meter provider, and every metric has a test that reads it back through `InMemoryMetricReader`.

## Logs

Every Compose service uses the `json-file` driver with `tag: "{{.Name}}"` and rotates at 5 MB × 3 files. The tag names the container on every line; the observability stack collects only tagged containers and uses the tag as the service name, so a new service needs the same logging options. Rotation drops files a collector has not read yet, and recreating a container deletes its log file.

| Container | Format |
|---|---|
| backend | One JSON object per line; events below |
| nginx | Access log: one JSON object per request (below). Error log: plain text, since the open-source build has no JSON format |
| db | PostgreSQL's default plain text |

The Nginx access log (`log_format json` in `nginx/nginx.conf`) has: time, client address, method, `uri` without the query string, status, sizes, `request_time`, upstream address, status and time, referer and user agent. Its `request_id` is the backend's `X-Request-ID` response header, so a proxied request has the same ID in the Nginx and backend logs; it is empty for responses not produced by the backend. The Nginx access log records neither `X-API-Key` nor `Authorization`.

### Backend log events

Application logs are newline-delimited JSON on stdout. Set `APP_ENV=DEV` for DEBUG logs or `APP_ENV=PROD` for INFO logs; both modes use the same JSON fields. Request bodies and query strings are not logged.

- Each HTTP request has one `request_completed` event with `request_id`, `client_ip`, method, path, status code and duration in milliseconds. Other logs emitted while handling that request carry its `request_id` and `client_ip`.
- An authenticated request also has one INFO `request_authenticated` event with `principal` (the API key's name, or the email behind a session cookie) and `role`. The key itself is never logged.
- Google sign-in logs INFO `login_succeeded` (`principal`, `role`), WARNING `login_rejected` with a `reason` (`email_unverified`, `sub_mismatch`, `disabled`, `signup_conflict` or `google_error`), and INFO `logout`. Failed logins live only in these logs.
- Application errors are logged once, where they are turned into a response, with `error_code` and `error_type`: an anticipated rejection (status below 500) is an INFO `application_rejection` event that also carries the public `error_message` but no traceback; a mapped server failure is an ERROR `application_failure` event with the full exception chain. An exception no handler classified is an ERROR `unhandled_request_exception` event with its traceback, logged by the request middleware while the request context is still active, so it carries `request_id` as well.

The response includes `X-Request-ID`; a client-supplied value is accepted only when it contains 1–64 ASCII letters, digits, dots, underscores or hyphens, otherwise the server generates one. `client_ip` comes from the ASGI connection address; deployments must explicitly configure trusted proxies before relying on forwarded addresses (see [OPERATIONS.md](OPERATIONS.md#proxy-and-networks)).

### Folder watcher log events

On the host its lines go to its own terminal; as the Compose service `watcher` they go to the container logs like the backend's. It uses the same JSON format and `APP_ENV` levels as the backend, records no metrics, and never logs the API key. Every event below has `logger` set to `clarifin.watcher`, whichever module emits it.

Each `reason` stands for one status; the full table is in [ARCHITECTURE.md](ARCHITECTURE.md#folder-watcher).

- INFO `watcher_uploaded` per file moved to `done/`: `file`, `reason` (`ingested` for 201, `duplicate` for 200), `status_code`, `ticker`, `fiscal_year`, `quarter`, `filing_id`.
- WARNING `watcher_rejected` per file moved to `failed/`: `file`, `reason` (`invalid_upload` 400, `too_large` 413, `invalid_filing` 422, `ingest_failed` 500), `status_code`, `error_code`, `error_message`.
- WARNING `watcher_retry` per file left for the next poll: `file` and `reason` (`rate_limited` 429, `bad_gateway` 502, `unavailable` 503, `gateway_timeout` 504, or without an answer `connection`, `file_locked` or `changed`). `changed` means the file changed since it was listed, so it stays for the next poll.
- ERROR `watcher_stopped` before a non-zero exit: `status_code`, `error_code` and `error_message` of the stop exception (`WATCHER_UNAUTHENTICATED` 401, `WATCHER_FORBIDDEN` 403, `WATCHER_API_NOT_FOUND` 404, `WATCHER_UNEXPECTED_ANSWER` 502, whose message names the status the API answered).

### Report log events

Prompts and request text are never logged.

- WARNING `llm_fallback` when a provider is unreachable, timed out or answered 5xx and the next one is tried: `provider`, `next_provider`, `error_type` (the OpenAI client's exception class, such as `APIConnectionError` or `APITimeoutError`).
- INFO `llm_answered` when a provider produced the answer: `provider`.
- ERROR `web_context_unavailable` when a report is sent without web context, with the traceback: `error_code` (`WEB_SEARCH_UNAVAILABLE` for the search or the time limit, `LLM_UNAVAILABLE` for the writer), `error_type` (the exception class; `TimeoutError` means the time limit) and `status_code` (503, the status the failure stands for). The request itself still answers 200, so HTTP metrics do not show it.
- WARNING `web_search_cache_unavailable` when Redis could not serve or keep a search: `error_type`. The report searches without the cache.
- WARNING `web_search_not_configured` and `gemini_not_configured`, once at start-up, when `TAVILY_API_KEY` or `GEMINI_API_KEY` is missing.
- With tracing on, every line a report request writes once its trace has started also carries `trace_id`, the Langfuse trace id of that request, so a log line found in Loki opens its trace. That includes the request's `application_rejection` or `application_failure` and its `request_completed`. The request middleware clears it when the request ends, so other requests' lines have no `trace_id` field at all.

## Traces

Only the language-model and web-search work of `POST /v1/report` is traced, to Langfuse. Each request is one trace:

```
report                 input: request text · output: resolved ticker and years, number of web claims printed · metadata: request_id
├─ llm-attempt         reading the request, one per provider tried · metadata: provider, model
│  ├─ generation       one per model call, with prompt, reply, model and token counts
│  └─ tool             one per tool call, e.g. search_issuers, with its query and reply
├─ web-search          one per topic · input: query · output: URLs found · metadata: topic, cache (hit or miss)
└─ llm-attempt         writing the web context, as above but without tools
```

- **Failures.** A `report` or `llm-attempt` span whose block raises is marked `ERROR` with the application error code (`ISSUER_NOT_FOUND`, `LLM_UNAVAILABLE`) or, for any other exception, its class name only; the exception's text and stack trace are not exported, since they may hold request data. A failed generation or tool call is recorded by Langfuse's LangChain handler, which keeps the error's text, such as the provider's error reply. With `LLM_INTENT_PROVIDER=auto` a fallback shows as a failed `llm-attempt` followed by a successful one under a root that succeeded.
- **Failed web context.** A failed search marks its `web-search` span `ERROR`, and a failed writer its `llm-attempt`, under a root that succeeded. Overrunning the time limit cancels the work without marking either span; the log event says so.
- **What leaves the server.** The request text, prompts (the web pages found included), model replies and tool results go to Langfuse; the caller's email, principal and API key do not. Spans carry the environment (`APP_ENV` in lower case) and the release (the app version).
- **Isolation.** Langfuse's tracer provider is its own: HTTP, database and Redis spans, when they arrive, will not reach Langfuse. Every Langfuse call goes through the client the app built, found by its public key, never through Langfuse's process-wide default client.
- **Tests** never reach Langfuse: the test fixture clears the `LANGFUSE_*` variables and stops that settings group reading `.env`, and tracing tests keep spans in memory.

## Database statistics

The observability stack reads PostgreSQL statistics through its own role, `postgres_exporter`, with `pg_monitor`: no access to table data, at most 3 connections. The role is created by that repo, not by a migration, and disappears when the database volume is recreated.

## Collecting locally

Start this stack first (it creates the `clarifin` network), then the `ClarifinObservability` stack next to this repository, and set `OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318` for the backend.

## Not yet

- Traces of HTTP, database and Redis work: the OTel SDK with SQLAlchemy and HTTP-client instrumentation, `span_id` added to the JSON log fields, those spans to Tempo. Language-model spans stay in Langfuse.
