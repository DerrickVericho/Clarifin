# Backend architecture

How the backend is built: its components, how a request flows through them, and why they are separated. Components are named by package, class or function, never by file path, so this document survives files being moved or split.

## Packages

| Package | Holds | Never |
|---|---|---|
| `shared` | Infrastructure every feature uses: settings, resources, middleware, exception base and handlers, telemetry, health checks, database table mappings | Imports from a feature |
| `auth` | API keys, users, Google sign-in, browser sessions, the role check, and the terminal commands that administer them | Filing logic |
| `extraction` | Filing upload: request handling, ZIP validation, the parser, persistence, and the folder watcher | Auth's services or repositories; it uses only the role dependency and its records |

Features import from `shared`; nothing in `shared` imports from a feature. A feature declares its own error classes, statuses and response schemas, so `shared` never lists a feature's codes.

## Composition

`create_app(settings=None)` is the composition entry point: it registers the one root router and the middleware stack and manages startup and shutdown resources. Uvicorn runs it with `main:create_app --factory`, so importing the module reads no environment; tests call the same factory and replace the resources with an engine bound to their temporary tables.

The root router gathers every feature router under one `APIRouter(prefix="/v1")` and, with the health router, into the single router the app registers, so a new feature adds one line there. `/health` and `/health/db` stay unversioned because container health checks call them.

The lifespan stores one frozen `AppResources` (engine, session factory, upload limits, Redis client, auth settings) on `app.state.resources` and clears it at shutdown. `get_resources` is the only reader of `app.state` and returns nothing outside that lifetime.

`configure_middleware` assembles the whole stack in one place: the upload body limit innermost, then Starlette's `SessionMiddleware` for the OAuth state cookie, then request logging outermost.

### Settings

A root `Settings` model holds the setting groups as `app`, `database`, `redis`, `auth`, `upload` and `telemetry`; `create_app()` reads it once through `get_settings()`, cached with `functools.lru_cache`, unless a test passes its own `Settings`, and hands each group to the code that needs it. A test that changes the environment constructs a settings class directly. The settings classes are the one place configuration is read.

## Upload flow

The upload flow is shared request middleware → authentication dependency → router → `ExtractionService` → ZIP validation and parser → `FilingRepository` → PostgreSQL.

The upload body-limit middleware caps the whole request to `UPLOAD_MAX_BYTES + 65,536` bytes before multipart parsing, including requests without Content-Length, so the protection runs before the endpoint can allocate upload storage. The application configures it for `POST /v1/filings` as a literal path; a test fails if that path is not the real upload route, and the byte ceiling is derived from the upload limits at startup.

FastAPI first resolves `require_role`, which looks the API key up through the resources and answers 503 `SERVICE_UNAVAILABLE` when there are none, so availability and authentication answer before request validation and the multipart check. FastAPI reads the multipart body before it runs dependencies, so an unauthenticated upload is still received, up to the body limit, before it is rejected with 401. Nothing is unpacked, parsed or stored. The proxy's rate limit bounds that traffic.

The extraction router is the only extraction component that touches HTTP. It checks that the multipart form has one `file` field, builds `ExtractionService` from the resources, calls `ingest_package` with the upload stream, closes the upload file and serializes the result. ZIP validation then checks the archive's paths, layout and resource limits before anything is extracted.

The service validates every member before extraction, extracts to a per-request temporary directory, hashes sorted filenames and contents, checks for a duplicate, parses XML, shapes the four record sets and persists them. Blocking archive and XML work runs in the thread pool; database work uses SQLAlchemy `AsyncEngine` and `AsyncSession` with the asyncpg driver. Temporary files are cleaned on success, duplicate, failure or cancellation.

`ExtractionService` creates one `FilingRepository` from the application session factory at initialization. The service opens a session for deduplication and another for the write transaction, passing each session to repository methods; it still owns transaction boundaries. One transaction inserts `filing`, then `role`, `fact` and `disclosure`. PostgreSQL generates IDs and `ingested_at`. Any failure rolls the whole transaction back. The unique source-hash constraint also arbitrates concurrent duplicate uploads.

The service translates infrastructure or unexpected failures into safe extraction error classes and never imports FastAPI. It classifies database errors by SQLSTATE because the asyncpg dialect reports server-side connection, resource and shutdown errors as a generic `DBAPIError`: class `08` (connection), `53` (insufficient resources) and `57P` (shutdown or startup) become 503, as does `ENOSPC`; any other OS or database error, including a rejected insert, becomes 500 `INGEST_FAILED`. The parser depends only on application error types, never on FastAPI or SQL.

Each layer has its own record types. The database tables have SQLAlchemy mappings in `shared`, including database-generated IDs and timestamps; `role` follows its composite primary key `(filing_id, role_code)` and has no `id` column. The parser returns typed parser records, the service shapes them into persistence records and returns the stored filing result with child counts, and the router converts that result to Pydantic response models for validation, serialization and OpenAPI. The response boundary converts database JSONB warnings to the API list without making the repository depend on HTTP. The schema itself comes from the Alembic migrations.

## Folder watcher

The folder watcher is a separate client process inside the `extraction` package, not part of the server; `python -m extraction.watcher` runs it. It reads a local folder, a dedicated folder the browser downloads into, so it runs either on the host or as the optional Compose service `watcher` (profile `watcher`), which mounts that folder. Either way it reaches the backend only through the proxy's `POST /api/v1/filings` with an `uploader` API key; under Compose that is `http://nginx/api` on the `edge` network. From its own feature it imports only the response schemas, records and error classes, never the service, repository, parser or ZIP validation, and nothing from `auth`. A change to the ingest service therefore reaches the watcher only through the HTTP contract in [API.md](API.md#post-v1filings).

It has three parts: an entry point that reads settings, builds the HTTP client and turns a stop or Ctrl+C into an exit code; `FolderWatcher`, which holds the client, folder, limits and last snapshot and decides what each answer means; and file helpers that stamp, list, name and move files, kept apart from HTTP.

Every `INGEST_POLL_SECONDS` it lists the `*.zip` files directly inside `INGEST_WATCH_DIR`, oldest first, and takes only non-empty ones whose size and modification time have not changed since the previous poll. That stability check keeps out a file the browser or a copy is still writing, and the size check keeps out a browser's empty placeholder. It uploads one file at a time, and the response decides where the file goes. Each status has its own `reason` in the watcher's log, and `FolderWatcher`'s tables hold the same mapping:

| Status | Reason | Meaning | File | Watcher |
|---|---|---|---|---|
| 201 | `ingested` | A new filing was stored | moved to `done/`, renamed from the response's ticker, fiscal year, quarter and the first 12 characters of `source_sha256`; an earlier copy with that name is the same contents and is replaced | continues |
| 200 | `duplicate` | The same contents were already stored | as 201 | continues |
| 400 | `invalid_upload` | `INVALID_REQUEST`, `INVALID_ARCHIVE` or `MISSING_DEI` | moved to `failed/` as `<UTC timestamp>_<original name>`, beside a `.json` note with the HTTP status and the response's `code` and `message` | continues |
| 413 | `too_large` | `UPLOAD_LIMIT_EXCEEDED`, also for a file larger than `UPLOAD_MAX_BYTES`, checked before sending (the note's status is then empty) | as 400 | continues |
| 422 | `invalid_filing` | `INVALID_FILING` or `REQUEST_VALIDATION_ERROR` | as 400 | continues |
| 500 | `ingest_failed` | `INGEST_FAILED` or `INTERNAL_ERROR` | as 400 | continues |
| 429 | `rate_limited` | Over the proxy's rate limit | left in place for the next poll | continues |
| 502 | `bad_gateway` | The proxy reached no backend, for example while it restarts | as 429 | continues |
| 503 | `unavailable` | The database or temporary storage is unavailable | as 429 | continues |
| 504 | `gateway_timeout` | The backend outlasted the proxy's timeout | as 429 | continues |
| — | `connection`, `file_locked`, `changed` | No answer (connection error or timeout), a locked file, or a file changed since it was listed (checked before sending and again before moving) | as 429 | continues |
| 401 | — | The key is missing or revoked | left in place | raises `WatcherUnauthenticatedException` (`WATCHER_UNAUTHENTICATED`) and exits non-zero |
| 403 | — | The key lacks the `uploader` role | left in place | raises `WatcherForbiddenException` (`WATCHER_FORBIDDEN`) and exits non-zero |
| 404 | — | `INGEST_API_URL` does not lead to the endpoint | left in place | raises `WatcherNotFoundException` (`WATCHER_API_NOT_FOUND`) and exits non-zero |
| any other, or a 200/201 that is not the endpoint's response | — | The watcher cannot judge a file by it | left in place | raises `WatcherUnexpectedAnswerException` (`WATCHER_UNEXPECTED_ANSWER`, class status 502, the answered status in its message) and exits non-zero |

The folders are the watcher's whole state: no database table, no migration, and what happened to each file is visible in the file manager. `done/` and `failed/` sit inside the watched folder and are created on first use. A 500 goes to `failed/` rather than being retried because `INGEST_FAILED` is not a transient code; retrying it every poll would repeat the same failure forever. Only 429, 502, 503 and 504 mean "try later"; the proxy answers 502 or 504 while the backend restarts.

## Authentication

The auth dependency reads `X-API-Key` or the `clarifin_session` cookie (and refuses a bearer header), applies the one-credential rule and the CSRF guard, resolves the caller to a `Principal` through the auth services, and refuses callers whose role is not allowed. Keys and users are administered from the terminal, never over HTTP.

Google sign-in: the login route sends `state`, `nonce` and PKCE (`S256`); the state travels in the signed `clarifin_oauth_state` cookie (10 minutes, `HttpOnly`, `SameSite=Lax`) set by Starlette's `SessionMiddleware`. It answers 503 when `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` or `GOOGLE_REDIRECT_URI` is unset. On the callback, Authlib checks the state, exchanges the code and verifies the ID token. Only one component imports Authlib; it turns Google's callback into a `GoogleIdentity`, and tests replace that one step through the `google_verifier` dependency. The account must have `email_verified` and not be disabled. A new email is signed up as `user`; an email registered with `user add` keeps its role. Either way the first login links the email to Google's `sub`, and later logins match on `sub`. Success writes a `user_session` row and a Redis key, sets the cookie and redirects to the `next` path the login route saved in the same signed cookie (`/` when it was missing or unsafe). Google's own tokens are discarded.

The `clarifin_session` cookie holds a random 32-byte token; Postgres and Redis store only its SHA-256. Each request with the cookie costs one Redis `GET` of `session:<token_sha256>`; the database is not read. The value holds the user ID, email, role and the Google profile photo URL from sign-in (`null` unless HTTPS). Logout ends the session in Redis and stamps `revoked_at`. API keys are looked up in the database on every request, so revocation takes effect at once. Failed logins live only in the logs; there is no table for them.

## Exceptions

The rules for application errors are in [app/ERRORS.md](app/ERRORS.md). The design choices specific to this backend: archive, missing-DEI and `UploadLimitException` derive directly from `AppException`, and only extraction-contract violations share `PackageException` (`INVALID_FILING`). `UploadLimitException` lives in `shared` because both the body-limit middleware and ZIP validation raise it, each with its own limit in the message. The folder watcher has one class per answer that stops it and never turns them into a response, only into the `watcher_stopped` log and exit code 1. Sign-in refusals raise `LoginRejectedException`, which the callback catches and turns into a redirect; its reason goes only to the log.

`configure_exception_handlers` installs handlers for application errors, FastAPI and Starlette HTTP errors, request validation, and unexpected exceptions; the public response model and serializer sit beside it in `shared`. The global application handler calls `app_error_response`, which reads the status from the exception class, logs the failure once, and serializes the public response. The upload body-limit middleware calls the same function because it rejects requests before FastAPI can invoke a handler. The request logging middleware answers an unclassified exception itself (500 `INTERNAL_ERROR`) rather than re-raising it to the server. `/health/db` keeps its readiness response because it returns a status rather than raising an exception.

## Tests

The test tree mirrors the package layout of the source tree; tests of the whole application (startup, readiness, migrations) sit at its root. Tests run against the real PostgreSQL and Redis containers.

- **Parser:** extraction and the regression digest from the one checked-in filing archive, with no database.
- **ZIP validation:** unsafe archive rejection.
- **Ingest:** the HTTP API and real PostgreSQL persistence, duplicate handling, revisions, rollback and cleanup, using the same archive.
- **Request boundary and exceptions:** the standalone middleware, the shared response serializer, class metadata, handler registration, safe messages, and one status per error code.
- **Folder watcher:** single files against the real application and PostgreSQL with the same archive, a mock transport for the proxy's answers and the poll loop, the `done/`, `failed/` and exit outcomes, and that a file still growing or changed since it was listed is left alone.

A shared fixture extracts the archive once per test session.
