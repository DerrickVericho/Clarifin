# Filing ingestion API

Service 1 accepts one issuer's IDX `inlineXBRL.zip` and returns a summary only after the database transaction commits. Parsing is deterministic and uses no language model.

## Run with Docker Compose

```powershell
Copy-Item .env.example .env
docker compose up -d --build
docker compose ps
```

The backend defaults to `APP_ENV=PROD` under Compose and then refuses to start with a default database password. `.env.example` sets `APP_ENV=DEV`; a production `.env` must set a real `POSTGRES_PASSWORD`.

Interactive OpenAPI documentation is available through Nginx at `http://127.0.0.1:8080/api/docs`. `GET /health` reports process liveness and is the backend container's Docker health check; `GET /health/db` executes `SELECT 1` and returns 200 when ready or 503 when PostgreSQL is unavailable.

The Nginx container listens at `http://127.0.0.1:8080` by default; set `NGINX_PORT` to change its local host port. It routes `/api/` to the backend after removing that prefix, so `/api/health` reaches backend `/health` and `/api/v1/filings` reaches backend `/v1/filings`. Feature endpoints are versioned under `/v1`: `src/router.py` gathers every feature router under one `APIRouter(prefix="/v1")` and, with the health router, into the single `router` that `main.py` registers, so a new feature adds one line there; `/health` and `/health/db` stay unversioned because container health checks call them. The backend uses `/api` as its ASGI root path so the interactive docs load their OpenAPI schema through the proxy. The `/` route expects a future `frontend` service listening on port 80 on the `edge` network; until then it returns 502 without preventing Nginx from starting. The current proxy is local HTTP only.

**Rate limits.** Nginx throttles by caller address, before the backend is reached. Every `/api/` request shares one budget of 10 per second with a burst of 20. `/api/v1/auth/google/` (the login redirect and the callback) has its own, stricter budget of 10 per minute with a burst of 5, because each call costs a round trip to Google. Past either budget, Nginx answers 429 with `Retry-After: 60` and the usual error envelope, code `RATE_LIMITED`; that response carries no `X-Request-ID`, because the backend never saw the request. The counters live in each Nginx process's shared memory, so they hold for one Nginx container; several containers would each count separately. The address is the TCP peer, so a load balancer in front of Nginx would put every caller in one bucket until `real_ip` is configured.

## Logging

Application logs are newline-delimited JSON on stdout. Set `APP_ENV=DEV` for DEBUG logs or `APP_ENV=PROD` for INFO logs; both modes use the same JSON fields. Each HTTP request has one `request_completed` event with `request_id`, `client_ip`, method, path, status code and duration in milliseconds. Other logs emitted while handling that request carry its `request_id` and `client_ip`. An authenticated request also has one INFO `request_authenticated` event with `principal` (the API key's name, or the email behind a session cookie) and `role`. Google sign-in logs INFO `login_succeeded` (`principal`, `role`), WARNING `login_rejected` with a `reason` (`email_unverified`, `sub_mismatch`, `disabled`, `signup_conflict` or `google_error`), and INFO `logout`. Failed logins live only in these logs; there is no table for them. Application errors are logged once, where they are turned into a response, with `error_code` and `error_type`: an anticipated rejection (status below 500) is an INFO `application_rejection` event that also carries the public `error_message` but no traceback; a mapped server failure is an ERROR `application_failure` event with the full exception chain. An exception no handler classified is an ERROR `unhandled_request_exception` event with its traceback, logged by the request middleware while the request context is still active, so it carries `request_id` as well. The response includes `X-Request-ID`; a client-supplied value is accepted only when it contains 1–64 ASCII letters, digits, dots, underscores or hyphens. Otherwise the server generates one. `client_ip` comes from the ASGI connection address; deployments must explicitly configure trusted proxies before relying on forwarded addresses. Request bodies and query strings are not logged.

Metrics are exported over OTLP/HTTP when `OTEL_EXPORTER_OTLP_ENDPOINT` is set and are off otherwise; see `docs/OBSERVABILITY.md`.

Compose uses two networks. `edge` (Docker name `clarifin-edge`) holds Nginx and the backend; `clarifin` holds the backend, PostgreSQL and the observability stack. Only the backend joins both, so Nginx cannot reach PostgreSQL directly. The backend listens on port 8000 only inside these networks; no backend port is published to the host. Nginx reaches it by the `backend` service name. Nginx overwrites `X-Forwarded-For` with the caller's address, and uvicorn runs with `--forwarded-allow-ips "*"` so `client_ip` is the caller rather than the Nginx container. Trusting every peer is safe only while port 8000 stays unpublished; publishing it would let any client forge `client_ip`. Nginx mounts `nginx/nginx.conf` and `nginx/conf.d/` read-only. Rebuild after source or dependency changes:

```powershell
docker compose up -d --build backend
docker compose logs -f backend
```

## Authentication

`POST /v1/filings` requires exactly one credential: an API key in the `X-API-Key` header, or the `clarifin_session` cookie set by Google sign-in. Keys belong to machine callers: an agent, a script, or a person using curl. People sign in with Google in the browser (below). `Authorization: Bearer` is never accepted. `/health`, `/health/db` and `/docs` need no credential.

Issue, list and revoke keys from a terminal. A key reads `clf_` followed by 43 URL-safe characters; the prefix only marks a leaked key as Clarifin's, and keys issued before it still work. The secret is printed once at creation and never stored; the database keeps only its SHA-256 (see [schema/AUTH.md](schema/AUTH.md)). Inside Compose:

```bash
docker compose exec -e PYTHONPATH=src backend python -m auth.cli create agent-upload --role uploader
docker compose exec -e PYTHONPATH=src backend python -m auth.cli list
docker compose exec -e PYTHONPATH=src backend python -m auth.cli revoke agent-upload
```

From the host (Git Bash), against the database in `.env`: `PYTHONPATH=src uv run python -m auth.cli list`.

| Role | May |
|---|---|
| `user` | sign in; may not upload (reading reports is its future use) |
| `uploader` | upload filings |
| `admin` | upload filings and, later, administrative endpoints |

| Request | Response |
|---|---|
| no credential, unknown key, revoked key, unknown or ended session, a bearer token, or a key and a cookie at once | 401 `UNAUTHENTICATED` with `WWW-Authenticate: APIKey header="X-API-Key"`; the body never says which |
| a cookie-authenticated write (not `GET`/`HEAD`) that fails the CSRF guard | 403 `CSRF_REJECTED` |
| a known caller whose role is not allowed | 403 `FORBIDDEN` |
| the database cannot be reached to check a key, or Redis to check a session | 503 `SERVICE_UNAVAILABLE` |

Revoking takes effect on the next request: every request looks the key up again. A successful check logs one INFO `request_authenticated` event with the key's `principal` name and `role`; the key itself is never logged, and the Nginx access log records neither `X-API-Key` nor `Authorization`.

### Google sign-in

Any Google account with a verified email may sign in. Its first login signs it up with the role `user`, which may sign in but not upload. Raising a role is manual, from a terminal. `role` and `disable` also end every active session of that person at once, because a session carries the role it started with; with `role`, the person signs in again to get the new one. `add` registers an email with a role before its first login, so that person starts with it:

```bash
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user list
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user role analyst@example.com --role uploader
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user add analyst@example.com --role admin
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user disable analyst@example.com
```

| Endpoint | Behaviour |
|---|---|
| `GET /v1/auth/google/login` | 302 to Google with `state`, `nonce` and PKCE (`S256`), scope `openid email profile`, no offline access. The state travels in the signed `clarifin_oauth_state` cookie (10 minutes, `HttpOnly`, `SameSite=Lax`). 503 when `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` or `GOOGLE_REDIRECT_URI` is unset. |
| `GET /v1/auth/google/callback` | Authlib checks the state, exchanges the code and verifies the ID token. The account must have `email_verified` and not be disabled. A new email is signed up as `user`; an email registered with `user add` keeps its role. Either way the first login links the email to Google's `sub`. Later logins match on `sub`, so another Google account can never take over an email. Success: a `user_session` row, a Redis key, the `clarifin_session` cookie and 302 to `/`. Any refusal: 302 to `/?login=failed` and no cookie; the reason is logged, never shown. Google's own tokens are discarded. |
| `POST /v1/auth/logout` | Ends the session in Redis and stamps `revoked_at`, then clears the cookie: 204. Needs the CSRF guard. Ending an already-ended session is still 204. |
| `GET /v1/auth/me` | `{"email": ..., "role": ...}` for the session cookie; 401 without one. API keys are not accepted here. |

The `clarifin_session` cookie holds a random 32-byte token; Postgres and Redis store only its SHA-256. It is `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age` = `SESSION_TTL_HOURS` (default 168, never renewed), and `Secure` unless `SESSION_COOKIE_SECURE=false` (plain `http://localhost` only). Each request with the cookie costs one Redis `GET` of `session:<token_sha256>`; the database is not read.

**CSRF guard.** A cookie-authenticated request that is not `GET` or `HEAD` must send `X-Clarifin-CSRF: 1` and come from the app's own origin: `Sec-Fetch-Site: same-origin`, or, when a browser sends no Fetch Metadata, an `Origin` equal to the scheme and host of `GOOGLE_REDIRECT_URI` (with that unset, the fallback refuses every request). API-key requests skip the guard, because a browser never attaches that header on its own. There is no CORS.

FastAPI reads the multipart body before it runs dependencies, so an unauthenticated upload is still received, up to the body limit, before it is rejected with 401. Nothing is unpacked, parsed or stored. The proxy's rate limit (above) bounds that traffic.

## POST /v1/filings

Content type: `multipart/form-data`. Send exactly one field named `file`, containing the original ZIP. No client-supplied issuer, quarter or fiscal year is needed: these are read from the DEI. The filename and declared media type are not trusted as proof of ZIP content.

Download a filing from IDX's [Financial and Annual Reports page](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan/) and upload its original `inlineXBRL.zip`.

```powershell
curl.exe -X POST http://127.0.0.1:8080/api/v1/filings -H "X-API-Key: <secret>" -F "file=@C:/path/inlineXBRL.zip;type=application/zip"
```

The proxy accepts bodies up to 26 MiB; increase that ceiling alongside application upload limits if those limits change.

An archive may contain role HTML files at its root or inside one wrapper directory. It must contain exactly one `1000000.html`. All files must belong to that one flat package. Other file types, duplicate paths, deeper or mixed layouts, encrypted archives, links, special files, absolute paths and traversal paths are rejected.

The service validates every member before extraction, extracts to a per-request temporary directory, hashes sorted filenames and contents, checks for a duplicate, parses XML, shapes the four record sets and persists them. Blocking archive/XML work runs in the thread pool; database work uses SQLAlchemy `AsyncEngine` and `AsyncSession` with the asyncpg driver. Temporary files are cleaned on success, duplicate, failure or cancellation.

One transaction inserts `filing`, then `role`, `fact` and `disclosure`. PostgreSQL generates IDs and `ingested_at`. Any failure rolls the whole transaction back. The unique source-hash constraint also arbitrates concurrent duplicate uploads.

## Response

- **201 Created**: new package committed, `status = "ingested"`.
- **200 OK**: package already exists, `status = "duplicate"`; no rows changed.

Both return the same JSON fields:

| Field | Meaning |
|---|---|
| `status` | `ingested` or `duplicate` |
| `filing_id` | Stored parent ID |
| `source_sha256` | Sorted package-content hash, independent of ZIP compression/wrapper |
| `ingested_at` | Original database ingestion timestamp, including for duplicates |
| `filing` | `ticker`, `entity_name`, `fiscal_year`, `quarter` from the filing |
| `stored` | Actual DB counts: `roles`, `numeric_facts`, `disclosures` |
| `warnings` | Stored extraction warnings; empty list for a clean run |

An altered filing for the same issuer and period is accepted as another parent. Identical contents in a renamed or recompressed ZIP remain a duplicate. Duration facts describe the current year-to-date period; comparisons from prior periods are excluded by the extraction rules.

## Exceptions

Ingestion exceptions use this shape:

```json
{"error": {"status_code": 400, "code": "MISSING_DEI", "message": "Package does not contain 1000000.html"}}
```

All custom application failures, including upload-form and parser failures, inherit `shared.exceptions.errors.AppException`. A class owns a machine-readable `code`, its HTTP `status_code`, a safe `default_message` and optional response `headers` (for example `WWW-Authenticate` on 401) as class variables, so each feature declares its statuses next to its codes and `shared` never lists a feature's codes. A class never imports FastAPI or Starlette; the status is a plain integer. Subclasses that inherit a code also inherit its status, and a class that declares none inherits `AppException`'s 500. Inheritance therefore groups only failures that share one code: archive, missing-DEI and the one `UploadLimitException` derive directly from `AppException`, and only extraction-contract violations share `PackageException` (`INVALID_FILING`), so catching a parent class never mixes statuses. A message that never varies is the class's `default_message`, not text repeated at each raise site. One code has one class: the body-limit middleware and ZIP validation both raise `shared.exceptions.errors.UploadLimitException`, each with its own limit in the message. A test fails if two application error classes give one code different statuses. A message returned for a status below 500 is part of the public contract: it names the filing's own concepts, roles or limits, never file paths, Python representations or the text of a foreign exception. The one configuration call in `main.py` installs handlers for application errors, FastAPI/Starlette HTTP errors, request validation, and unexpected exceptions. The response model and serializer live in `shared.exceptions.exception_handlers`. Each error body includes `status_code` matching the HTTP response status. Existing Extraction status codes and machine-readable codes, including `INVALID_ARCHIVE`, are unchanged.

| Status | Code | Meaning |
|---|---|---|
| 400 | `INVALID_REQUEST` | More than one multipart item was provided |
| 400 | `INVALID_ARCHIVE` | Unsafe, corrupt or ambiguous archive/package |
| 400 | `MISSING_DEI` | Required metadata file absent |
| 401 | `UNAUTHENTICATED` | Missing, unknown, revoked or ambiguous credential (see [Authentication](#authentication)) |
| 403 | `FORBIDDEN` | The key's role may not upload |
| 413 | `UPLOAD_LIMIT_EXCEEDED` | Request, compressed ZIP or extraction ceiling exceeded |
| 422 | `INVALID_FILING` | Package violates the deterministic extraction contract |
| 503 | `SERVICE_UNAVAILABLE` | No configured database sessions, so credentials cannot be checked; unreachable database, closed connection or pool timeout; a server error in SQLSTATE class `08` (connection), `53` (insufficient resources) or `57P` (shutdown or startup); temporary storage full (`ENOSPC`) |
| 500 | `INGEST_FAILED` | Unexpected failure, including any other OS error such as a missing file or denied permission, or any other database error, including a rejected insert; no partial package committed |

Missing/incorrect `file` fields return 422 with `REQUEST_VALIDATION_ERROR` and safe field details, for example `{"error":{"status_code":422,"code":"REQUEST_VALIDATION_ERROR","message":"Request validation failed","details":[{"field":"body.file","message":"Field required"}]}}`. The supplied value is never echoed. Malformed multipart syntax and other HTTP errors use the same `error` envelope, with code `HTTP_<status>`; 404 and 405 follow this rule. Unexpected failures return 500 `INTERNAL_ERROR` with a generic message and the request's `X-Request-ID`; the request middleware answers an unclassified exception itself rather than re-raising it to the server. Application errors with status 500 or higher return their class's safe default message, never a caller-supplied detail. Internal exception details are logged, never returned to clients. `/health/db` keeps its readiness response because it returns a status rather than raising an exception.

## Limits

All settings are positive integers, loaded at startup. Every environment variable the application reads is declared in `src/shared/config/settings.py`, grouped as `AppSettings`, `DatabaseSettings`, `RedisSettings`, `AuthSettings`, `UploadSettings` and `TelemetrySettings`; each field is named after its variable. A root `Settings` model holds the groups as `app`, `database`, `redis`, `auth`, `upload` and `telemetry`; `create_app()` reads it once through `get_settings()`, cached with `functools.lru_cache`, unless a test passes its own `Settings`, and hands each group to the code that needs it. A test that changes the environment constructs a settings class directly. That module is also the only place `.env` is loaded; the path is the repository root's `.env`, whatever the working directory, and a missing file is ignored. A variable set in the process environment overrides the file. `DATABASE_URL` and `POSTGRES_PASSWORD` are secrets: their values are masked in `repr`, logs and tracebacks, and only the DSN passed to the database engine contains them. With `APP_ENV=PROD` the application refuses to start while the database password is a well-known default (`clarifin`, the code default, or `postgres`, the Compose fallback). `REDIS_URL` (default `redis://:clarifin@127.0.0.1:6379/0`; Compose points it at the `redis` service) is a secret too, and PROD refuses it while its password is `clarifin` or empty. Redis holds active browser sessions; the client connects on first use, so the API starts without Redis and only cookie requests answer 503. `AuthSettings` holds `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (a secret), `GOOGLE_REDIRECT_URI` (required, no default; locally `http://localhost:8080/api/v1/auth/google/callback`, and it must match the Google console exactly), `OAUTH_STATE_SECRET` (signs the OAuth state cookie; unset means random per process, which suits one worker), `SESSION_TTL_HOURS` and `SESSION_COOKIE_SECURE`. `UploadSettings` holds the ceilings below and their defaults:

| Environment variable | Default |
|---|---|
| `UPLOAD_MAX_BYTES` | 26,214,400 bytes (25 MiB compressed ZIP) |
| `UPLOAD_MAX_UNCOMPRESSED_BYTES` | 209,715,200 bytes (200 MiB total extracted) |
| `UPLOAD_MAX_FILE_BYTES` | 26,214,400 bytes (25 MiB per extracted file) |
| `UPLOAD_MAX_FILES` | 200 archive entries, including directories |

The shared ASGI upload middleware caps the whole request to `UPLOAD_MAX_BYTES + 65,536` bytes for multipart overhead before multipart parsing, including requests without Content-Length. The application configures it for `POST /v1/filings` as a literal path; a test fails if that path is not the real upload route, and derives its byte ceiling from the Extraction upload limits at startup. This caps storage per request; deployments should independently configure request timeouts and concurrent-request limits.

Bulk uploads and background jobs are outside this endpoint's contract.

## Implementation responsibilities

The upload flow is shared request middleware → authentication dependency → router → `ExtractionService` → ZIP validation/parser → repository → PostgreSQL. The lifespan stores one frozen `AppResources` (engine, session factory, upload limits, Redis client, auth settings) on `app.state.resources` and clears it at shutdown; `shared.resources.get_resources` is the only reader of `app.state` and returns nothing outside that lifetime. FastAPI first resolves `auth.dependencies.require_role`, which looks the API key up through those resources and answers 503 `SERVICE_UNAVAILABLE` when there are none, so availability and authentication answer before request validation and the multipart check. The endpoint then checks that the multipart form has one `file` field, builds `ExtractionService` from the resources, calls `ingest_package` with the upload stream, closes the upload file and serializes the result. The service translates infrastructure or unexpected failures into safe Extraction error classes and never imports FastAPI. `validation.py` checks the ZIP's paths, layout and resource limits after the multipart request has been accepted. The service also shapes parsed facts and commits the parent and child rows in one transaction. `ExtractionService` creates one `FilingRepository` from the application session factory at initialization. The service opens a session for deduplication and another for the write transaction, passing each session to repository methods; it still owns transaction boundaries. The service classifies database errors by SQLSTATE because the asyncpg dialect reports server-side connection, resource and shutdown errors as a generic `DBAPIError`. The global application handler calls `app_error_response`, which reads the status from the exception class, logs the failure once, and serializes the public response. The shared body-limit middleware calls the same function because it rejects requests before FastAPI can invoke a handler. Filing parsing depends only on application error types, never on FastAPI or SQL.

The four database tables have SQLAlchemy mappings in `shared/models/financial_report.py`, including database-generated IDs and timestamps. `role` follows its existing composite primary key `(filing_id, role_code)` and has no `id` column. Typed parser records live in `parser/models.py`, and the stored filing result with child counts lives in `records.py`. The endpoint converts the result to Pydantic models in `schemas.py` for response validation, serialization and OpenAPI. The response boundary converts database JSONB warnings to the API list without making the repository depend on HTTP. The backend container applies Alembic migrations (`db/migrations/`) before Uvicorn starts; `db/schema.sql` is generated from them (see [SCHEMA.md](SCHEMA.md) section 8).

| File under `src/` | Purpose and reason for separation |
|---|---|
| `shared/middleware/upload_body_limit.py` | Bound the raw request before multipart parsing can allocate upload storage; this protection runs before the endpoint. `configure_middleware` in `shared/middleware/__init__.py` passes its byte ceiling, `UPLOAD_MAX_BYTES + 65,536`, when it adds the middleware. That function assembles the whole stack in one place: the upload limit innermost, then Starlette's `SessionMiddleware` for the OAuth state cookie, then request logging outermost. |
| `auth/dependencies.py` | Read `X-API-Key` or the `clarifin_session` cookie (and refuse a bearer header), apply the one-credential rule and the CSRF guard, resolve the caller to a `Principal` through `auth/services.py`, and refuse callers whose role is not allowed. `auth/repositories.py` holds the `api_key`, `app_user` and `user_session` SQL, `auth/cli.py` the terminal commands, `auth/errors.py` the 401, 403 and 503 classes. |
| `auth/router.py`, `auth/google.py` | Serve login, callback, logout and `/me`. Only `google.py` imports Authlib; it turns Google's callback into a `GoogleIdentity`, and tests replace that one step through the `google_verifier` dependency. |
| `shared/resources.py` | Define `AppResources` and `get_resources`, the one typed reader of `app.state`. |
| `shared/health.py` | Serve `/health` and `/health/db`; readiness reads the engine through `get_resources`. |
| `router.py` | Inject the application resources, validate the multipart request shape, build `ExtractionService`, call the service once, and serialize the result; the only Extraction module that touches HTTP. |
| `shared/exceptions/exception_handlers.py` | Configure the three exception layers and request validation; hold the shared public JSON response models, serializer and the logged application-error response. |
| `shared/exceptions/errors.py` | Define the `AppException` base (code, status, safe message) and `UploadLimitException`, raised by both the body-limit middleware and ZIP validation. |
| `schemas.py` | Define typed filing success responses, independently of internal parser records. |
| `validation.py` | Check ZIP paths, layout and resource limits, then extract safely; untrusted files are checked before filing parsing. |
| `services.py` | Hold the ingest service, temporary storage, deduplication, infrastructure-failure translation, child shaping and one transaction. |
| `repositories.py` | Hold the session factory in `FilingRepository`, execute SQLAlchemy async queries with the session supplied by the service, and return mapped storage models. |
| `errors.py` | Name extraction failures in ingest-stage order (request, archive, filing contract, infrastructure) with their stable codes, HTTP statuses and safe messages. |
| `shared/models/financial_report.py` | Map database tables only; HTTP schemas and parser records stay in extraction. |
| `parser/models.py` | Carry typed parser output and diagnostics before persistence. |
| `records.py` | Carry shaped child records and the stored ingest result. |
| `parser/xml.py` | Read XML primitives, contexts, dates and Decimal numbers; low-level XML rules are isolated from package orchestration. |
| `parser/extract.py` | Read DEI metadata, apply extraction rules to role facts and assemble one parsed package; these steps share a single extraction flow without shared class state. |
| `parser/hashing.py` | Compute filing identity and regression digests with deterministic input ordering. |
| `__init__.py`, `parser/__init__.py` | Mark Python packages; importing them performs no ingestion work. |

`src/main.py` holds `create_app(settings=None)`, the composition entry point: it registers the one router from `src/router.py` and the middleware stack and manages application startup/shutdown resources. Uvicorn runs it with `main:create_app --factory`, so importing `main` reads no environment; tests call the same factory and replace `app.state.resources` with an engine bound to their temporary tables.

`shared/telemetry/logging.py` configures JSON stdout logging with `logging.config.dictConfig`, and `shared/middleware/logging_middleware.py` attaches request correlation to handled HTTP responses, including upload-limit failures.

`tests/` mirrors the package layout of `src/`; repository-level tests (`test_runtime.py`, `test_migrations.py`) sit at its root. `extraction/test_validation.py` checks unsafe ZIP rejection; `extraction/parser/test_parser.py` checks extraction and the BBCA regression digest from `data-test/BBCAXBRL.zip`; `extraction/test_ingest.py` checks the API and real PostgreSQL persistence, duplicate handling, revisions, rollback and cleanup using the same archive; `test_runtime.py` checks startup and readiness; `shared/middleware/test_middleware.py` checks the standalone request boundary and shared response serializer; `shared/exceptions/test_exception_handlers.py` checks class metadata, handler registration and safe messages. `tests/conftest.py` extracts the shared archive once per test session.

## Verification

```powershell
uv run --env-file .env pytest --basetemp=.pytest_cache/filings-tests
uv run mypy src
uv run ruff check src tests
uv run ruff format --check src tests
```

Integration tests use session-local temporary tables created from `db/schema.sql` in the real PostgreSQL container. Application tables and existing filings remain untouched. Temporary tables disappear when the test connection closes.
