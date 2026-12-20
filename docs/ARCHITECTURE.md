# Backend architecture

How the backend is built. Callers need only [API.md](API.md); running it is in [OPERATIONS.md](OPERATIONS.md).

## Composition

`src/main.py` holds `create_app(settings=None)`, the composition entry point: it registers the one router from `src/router.py` and the middleware stack and manages application startup/shutdown resources. Uvicorn runs it with `main:create_app --factory`, so importing `main` reads no environment; tests call the same factory and replace `app.state.resources` with an engine bound to their temporary tables.

`src/router.py` gathers every feature router under one `APIRouter(prefix="/v1")` and, with the health router, into the single `router` that `main.py` registers, so a new feature adds one line there; `/health`, `/health/db` and `/health/vllm` stay unversioned because container health checks call them.

The lifespan stores one frozen `AppResources` (engine, session factory, upload limits, Redis client, auth settings, LLM settings, web search settings and the Langfuse tracing client, or none without keys) on `app.state.resources` and clears it at shutdown; `shared.resources.get_resources` is the only reader of `app.state` and returns nothing outside that lifetime.

### Settings

A root `Settings` model holds the setting groups as `app`, `database`, `redis`, `auth`, `upload`, `telemetry`, `langfuse`, `llm` and `websearch`; `create_app()` reads it once through `get_settings()`, cached with `functools.lru_cache`, unless a test passes its own `Settings`, and hands each group to the code that needs it. Each group reads the committed `config.env` first and the local `.env` after it, so `.env` wins. A test that changes the environment constructs a settings class directly. The variables themselves are listed in [OPERATIONS.md](OPERATIONS.md#configuration).

## Upload flow

The upload flow is shared request middleware → authentication dependency → router → `ExtractionService` → ZIP validation/parser → repository → PostgreSQL.

The shared ASGI upload middleware caps the whole request to `UPLOAD_MAX_BYTES + 65,536` bytes before multipart parsing, including requests without Content-Length. The application configures it for `POST /v1/filings` as a literal path; a test fails if that path is not the real upload route, and derives its byte ceiling from the Extraction upload limits at startup.

FastAPI first resolves `auth.dependencies.require_role`, which looks the API key up through the resources and answers 503 `SERVICE_UNAVAILABLE` when there are none, so availability and authentication answer before request validation and the multipart check. FastAPI reads the multipart body before it runs dependencies, so an unauthenticated upload is still received, up to the body limit, before it is rejected with 401. Nothing is unpacked, parsed or stored. The proxy's rate limit bounds that traffic.

The endpoint then checks that the multipart form has one `file` field, builds `ExtractionService` from the resources, calls `ingest_package` with the upload stream, closes the upload file and serializes the result. `validation.py` checks the ZIP's paths, layout and resource limits after the multipart request has been accepted.

The service validates every member before extraction, extracts to a per-request temporary directory, hashes sorted filenames and contents, checks for a duplicate, parses XML, shapes the four record sets and persists them. Blocking archive/XML work runs in the thread pool; database work uses SQLAlchemy `AsyncEngine` and `AsyncSession` with the asyncpg driver. Temporary files are cleaned on success, duplicate, failure or cancellation.

`ExtractionService` creates one `FilingRepository` from the application session factory at initialization. The service opens a session for deduplication and another for the write transaction, passing each session to repository methods; it still owns transaction boundaries. One transaction inserts `filing`, then `role`, `fact` and `disclosure`. PostgreSQL generates IDs and `ingested_at`. Any failure rolls the whole transaction back. The unique source-hash constraint also arbitrates concurrent duplicate uploads.

The service translates infrastructure or unexpected failures into safe Extraction error classes and never imports FastAPI. It classifies database errors by SQLSTATE because the asyncpg dialect reports server-side connection, resource and shutdown errors as a generic `DBAPIError`: class `08` (connection), `53` (insufficient resources) and `57P` (shutdown or startup) become 503, as does `ENOSPC`; any other OS or database error, including a rejected insert, becomes 500 `INGEST_FAILED`. Filing parsing depends only on application error types, never on FastAPI or SQL.

The four database tables have SQLAlchemy mappings in `shared/models/financial_report.py`, including database-generated IDs and timestamps. `role` follows its existing composite primary key `(filing_id, role_code)` and has no `id` column. Typed parser records live in `parser/models.py`, and the stored filing result with child counts lives in `records.py`. The endpoint converts the result to Pydantic models in `schemas.py` for response validation, serialization and OpenAPI. The response boundary converts database JSONB warnings to the API list without making the repository depend on HTTP. `db/schema.sql` is generated from the migrations (see [schema/SCHEMA.md](schema/SCHEMA.md) section 8).

## Report flow

The report flow is router → `ReportRequestService.prepare` → intent agent and year planning → `WebSearch.gather` → `render_report` → PDF response, all inside one `report` trace.

The intent agent reads the request and may only pick an issuer through its search tool; `ReportRequestService` accepts only a ticker that tool returned and plans the years in code. With the provider `auto`, a call reruns on Gemini from the original messages when vLLM is unreachable, times out or answers 5xx.

`WebSearch` is the one way into web search. It searches every topic at once behind a Redis cache, lets a model write claims from the pages found, and keeps a claim only when its URL belongs to that topic's results, every number written in digits is on that page (`.` and `,` are read alike, since separators differ by language), and it holds no link. Units, wording and the truth of the page are not checked, which is why each claim is printed with its source. Any failure or an overrun of the time limit is logged and returned as "unavailable" instead of raised, because a report does not depend on the web. A Redis failure during the search only costs the cache.

The writer's system prompt has two parts. `SYSTEM_PROMPT` in `writer.py` holds what may be claimed (sources, numbers, no financial-statement figures, forecasts or recommendations) and wins; `SKILL.md` beside it holds only the writing style and can be edited without touching code.

Inside `report/` imports run one way: `agents/` → `web_search/` → `llm/`. `dependencies.py` is the one place that builds model clients, agents and the web search from the application resources, so the router only names what it needs and tests replace it there. `pdf/` receives finished values and never searches, calls a model or reads the database.

## Folder watcher

`src/extraction/watcher/` is a separate client process, not part of the server. It reads a local folder, a dedicated folder the browser downloads into, so it runs either on the host or as the optional Compose service `watcher` (profile `watcher`), which mounts that folder. Either way it reaches the backend only through the proxy's `POST /api/v1/filings` with an `uploader` API key; under Compose that is `http://nginx/api` on the `edge` network. From its own feature it imports only `schemas.py`, `records.py` and `errors.py`, never the service, repository, parser or ZIP validation, and nothing from `auth`. A change to the ingest service therefore reaches the watcher only through the HTTP contract in [API.md](API.md#post-v1filings).

Every `INGEST_POLL_SECONDS` it lists the `*.zip` files directly inside `INGEST_WATCH_DIR`, oldest first, and takes only non-empty ones whose size and modification time have not changed since the previous poll. That stability check keeps out a file the browser or a copy is still writing, and the size check keeps out a browser's empty placeholder. It uploads one file at a time, and the response decides where the file goes. Each status has its own `reason` in the watcher's log (`folder.py` holds the same table):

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

Google sign-in: the login route sends `state`, `nonce` and PKCE (`S256`); the state travels in the signed `clarifin_oauth_state` cookie (10 minutes, `HttpOnly`, `SameSite=Lax`) set by Starlette's `SessionMiddleware`. It answers 503 when `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` or `GOOGLE_REDIRECT_URI` is unset. On the callback, Authlib checks the state, exchanges the code and verifies the ID token. The account must have `email_verified` and not be disabled. A new email is signed up as `user`; an email registered with `user add` keeps its role. Either way the first login links the email to Google's `sub`, and later logins match on `sub`. Success writes a `user_session` row and a Redis key, sets the cookie and redirects to the `next` path the login route saved in the same signed cookie (`/` when it was missing or unsafe). Google's own tokens are discarded.

The `clarifin_session` cookie holds a random 32-byte token; Postgres and Redis store only its SHA-256. Each request with the cookie costs one Redis `GET` of `session:<token_sha256>`; the database is not read. The value holds the user ID, email, role and the Google profile photo URL from sign-in (`null` unless HTTPS). Logout ends the session in Redis and stamps `revoked_at`. API keys are looked up in the database on every request, so revocation takes effect at once. Failed logins live only in the logs; there is no table for them.

## Exceptions

All custom application failures, including upload-form and parser failures and the folder watcher's stop exceptions, inherit `shared.exceptions.errors.AppException`. The watcher has one class per answer that stops it (401, 403, 404, and 502 for any answer it cannot judge), so its exceptions follow the same one-code-one-status rule; it never turns them into a response, only into the `watcher_stopped` log and exit code 1. A class owns a machine-readable `code`, its HTTP `status_code`, a safe `default_message` and optional response `headers` (for example `WWW-Authenticate` on 401) as class variables, so each feature declares its statuses next to its codes and `shared` never lists a feature's codes. A class never imports FastAPI or Starlette; the status is a plain integer. Subclasses that inherit a code also inherit its status, and a class that declares none inherits `AppException`'s 500. Inheritance therefore groups only failures that share one code: archive, missing-DEI and the one `UploadLimitException` derive directly from `AppException`, and only extraction-contract violations share `PackageException` (`INVALID_FILING`), so catching a parent class never mixes statuses. A message that never varies is the class's `default_message`, not text repeated at each raise site. One code has one class: the body-limit middleware and ZIP validation both raise `shared.exceptions.errors.UploadLimitException`, each with its own limit in the message. A test fails if two application error classes give one code different statuses.

A message returned for a status below 500 is part of the public contract: it names the filing's own concepts, roles or limits, never file paths, Python representations or the text of a foreign exception. Application errors with status 500 or higher return their class's safe default message, never a caller-supplied detail. Internal exception details are logged, never returned to clients.

The one configuration call in `main.py` installs handlers for application errors, FastAPI/Starlette HTTP errors, request validation, and unexpected exceptions. The response model and serializer live in `shared.exceptions.exception_handlers`. The global application handler calls `app_error_response`, which reads the status from the exception class, logs the failure once, and serializes the public response. The shared body-limit middleware calls the same function because it rejects requests before FastAPI can invoke a handler. The request middleware answers an unclassified exception itself (500 `INTERNAL_ERROR`) rather than re-raising it to the server. `/health/db` keeps its readiness response because it returns a status rather than raising an exception.

## Files

| File under `src/` | Purpose and reason for separation |
|---|---|
| `shared/middleware/upload_body_limit.py` | Bound the raw request before multipart parsing can allocate upload storage; this protection runs before the endpoint. `configure_middleware` in `shared/middleware/__init__.py` passes its byte ceiling, `UPLOAD_MAX_BYTES + 65,536`, when it adds the middleware. That function assembles the whole stack in one place: the upload limit innermost, then Starlette's `SessionMiddleware` for the OAuth state cookie, then request logging outermost. |
| `shared/middleware/logging_middleware.py` | Attach request correlation to handled HTTP responses, including upload-limit failures. |
| `shared/telemetry/logging.py` | Configure JSON stdout logging with `logging.config.dictConfig`; hold the `request_id`, `client_ip` and `trace_id` context variables the formatter reads. |
| `shared/telemetry/tracing.py` | The only module that imports Langfuse: build the client on its own tracer provider (`create_tracing`), run a block inside a span marked `ERROR` when it raises (`span`), and hand LangChain the callback handler bound to that client (`langchain_callbacks`). Everything takes `Tracing \| None`, so no keys means no tracing code runs. |
| `auth/dependencies.py` | Read `X-API-Key` or the `clarifin_session` cookie (and refuse a bearer header), apply the one-credential rule and the CSRF guard, resolve the caller to a `Principal` through `auth/services.py`, and refuse callers whose role is not allowed; `require_role(..., session_only=True)` ignores API keys so only a signed-in person passes. `auth/repositories.py` holds the `api_key`, `app_user` and `user_session` SQL, `auth/cli.py` the terminal commands, `auth/errors.py` the 401, 403 and 503 classes. |
| `auth/router.py`, `auth/google.py` | Serve login, callback, logout and `/me`. Only `google.py` imports Authlib; it turns Google's callback into a `GoogleIdentity`, and tests replace that one step through the `google_verifier` dependency. |
| `shared/resources.py` | Define `AppResources` and `get_resources`, the one typed reader of `app.state`. |
| `shared/health.py` | Serve `/health`, `/health/db` and `/health/vllm`; readiness reads the engine and the vLLM settings through `get_resources`. |
| `report/router.py`, `report/dependencies.py`, `report/services.py` | Serve `POST /v1/report`, wire it from the application resources, and run the [report flow](#report-flow). |
| `report/llm/` | Build the model clients and call them with fallback; knows nothing of agents or web search. |
| `report/agents/` | Hold the intent agent, its prompt, its tools and the issuer search behind them. |
| `report/web_search/` | Hold the cached search, the claim writer with its style guide, and the claim check; only `tavily.py` knows the search vendor. |
| `report/pdf/` | `report.py` decides what the PDF says; `document.py` writes it, for now as plain text over as many pages as it needs. |
| `router.py` | Inject the application resources, validate the multipart request shape, build `ExtractionService`, call the service once, and serialize the result; the only Extraction module that touches HTTP. |
| `shared/exceptions/exception_handlers.py` | Configure the three exception layers and request validation; hold the shared public JSON response models, serializer and the logged application-error response. |
| `shared/exceptions/errors.py` | Define the `AppException` base (code, status, safe message) and `UploadLimitException`, raised by both the body-limit middleware and ZIP validation. |
| `schemas.py` | Define typed filing success responses, independently of internal parser records, and the watcher's failure note. |
| `validation.py` | Check ZIP paths, layout and resource limits, then extract safely; untrusted files are checked before filing parsing. |
| `services.py` | Hold the ingest service, temporary storage, deduplication, infrastructure-failure translation, child shaping and one transaction. |
| `repositories.py` | Hold the session factory in `FilingRepository`, execute SQLAlchemy async queries with the session supplied by the service, and return mapped storage models. |
| `errors.py` | Name extraction failures in ingest-stage order (request, archive, filing contract, infrastructure) with their stable codes, HTTP statuses and safe messages; also one stop exception per answer that halts the folder watcher. |
| `shared/models/financial_report.py` | Map database tables only; HTTP schemas and parser records stay in extraction. |
| `parser/models.py` | Carry typed parser output and diagnostics before persistence. |
| `records.py` | Carry shaped child records, the stored ingest result and the watcher's file stamps. |
| `parser/xml.py` | Read XML primitives, contexts, dates and Decimal numbers; low-level XML rules are isolated from package orchestration. |
| `parser/extract.py` | Read DEI metadata, apply extraction rules to role facts and assemble one parsed package; these steps share a single extraction flow without shared class state. |
| `parser/hashing.py` | Compute filing identity and regression digests with deterministic input ordering. |
| `__init__.py`, `parser/__init__.py`, `watcher/__init__.py` | Mark Python packages; importing them performs no ingestion work. |
| `watcher/__main__.py` | Read the watcher's settings, build its HTTP client and turn a stop or Ctrl+C into an exit code; `python -m extraction.watcher` runs it. |
| `watcher/files.py` | Stamp, list, name and move the watcher's files and log a retry; file work stays apart from HTTP. |
| `watcher/folder.py` | `FolderWatcher` holds the client, folder, limits and last snapshot. It polls the watched folder, uploads each stable ZIP through the HTTP API and moves it by the response (see [Folder watcher](#folder-watcher)); a client process, separate from the server so it never touches the database or the parser directly. |

## Tests

`tests/` mirrors the package layout of `src/`; repository-level tests (`test_runtime.py`, `test_migrations.py`) sit at its root. `extraction/test_validation.py` checks unsafe ZIP rejection; `extraction/parser/test_parser.py` checks extraction and the BBCA regression digest from `data-test/BBCAXBRL.zip`; `extraction/test_ingest.py` checks the API and real PostgreSQL persistence, duplicate handling, revisions, rollback and cleanup using the same archive; `test_runtime.py` checks startup and readiness; `shared/middleware/test_middleware.py` checks the standalone request boundary and shared response serializer; `shared/exceptions/test_exception_handlers.py` checks class metadata, handler registration and safe messages; `extraction/watcher/test_watcher.py` processes single files against the real application and PostgreSQL with the same archive, uses a mock transport for the proxy's answers and the poll loop, and checks the `done/`, `failed/` and exit outcomes, and that a file still growing or changed since it was listed is left alone. `tests/conftest.py` extracts the shared archive once per test session. How to run them is in [OPERATIONS.md](OPERATIONS.md#verification).
