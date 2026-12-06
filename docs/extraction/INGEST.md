# Ingest

How a filing travels from an upload to PostgreSQL inside the `extraction` package, and how the folder watcher decides what each answer means for a file. What the filing's contents become is governed by the extraction rules; this document covers the request path around them.

## 1. Upload flow

The upload flow is shared request middleware → authentication dependency → router → `ExtractionService` → ZIP validation and parser → `FilingRepository` → PostgreSQL.

The upload body-limit middleware caps the whole request to `UPLOAD_MAX_BYTES + 65,536` bytes before multipart parsing, including requests without Content-Length, so the protection runs before the endpoint can allocate upload storage. The application configures it for `POST /v1/filings` as a literal path; a test fails if that path is not the real upload route, and the byte ceiling is derived from the upload limits at startup.

FastAPI first resolves `require_role`, which looks the API key up through the resources and answers 503 `SERVICE_UNAVAILABLE` when there are none, so availability and authentication answer before request validation and the multipart check. FastAPI reads the multipart body before it runs dependencies, so an unauthenticated upload is still received, up to the body limit, before it is rejected with 401. Nothing is unpacked, parsed or stored. The proxy's rate limit bounds that traffic.

The extraction router is the only extraction component that touches HTTP. It checks that the multipart form has one `file` field, builds `ExtractionService` from the resources, calls `ingest_package` with the upload stream, closes the upload file and serializes the result. ZIP validation then checks the archive's paths, layout and resource limits before anything is extracted.

The service validates every member before extraction, extracts to a per-request temporary directory, hashes sorted filenames and contents, checks for a duplicate, parses XML, shapes the four record sets and persists them. Blocking archive and XML work runs in the thread pool; database work uses SQLAlchemy `AsyncEngine` and `AsyncSession` with the asyncpg driver. Temporary files are cleaned on success, duplicate, failure or cancellation.

`ExtractionService` creates one `FilingRepository` from the application session factory at initialization. The service opens a session for deduplication and another for the write transaction, passing each session to repository methods; it still owns transaction boundaries. One transaction inserts `filing`, then `role`, `fact` and `disclosure`. PostgreSQL generates IDs and `ingested_at`. Any failure rolls the whole transaction back. The unique source-hash constraint also arbitrates concurrent duplicate uploads.

The service translates infrastructure or unexpected failures into safe extraction error classes and never imports FastAPI. It classifies database errors by SQLSTATE because the asyncpg dialect reports server-side connection, resource and shutdown errors as a generic `DBAPIError`: class `08` (connection), `53` (insufficient resources) and `57P` (shutdown or startup) become 503, as does `ENOSPC`; any other OS or database error, including a rejected insert, becomes 500 `INGEST_FAILED`. The parser depends only on application error types, never on FastAPI or SQL.

Each layer has its own record types. The database tables have SQLAlchemy mappings in `shared`, including database-generated IDs and timestamps; `role` follows its composite primary key `(filing_id, role_code)` and has no `id` column. The parser returns typed parser records, the service shapes them into persistence records and returns the stored filing result with child counts, and the router converts that result to Pydantic response models for validation, serialization and OpenAPI. The response boundary converts database JSONB warnings to the API list without making the repository depend on HTTP. The schema itself comes from the Alembic migrations.

## 2. Folder watcher

The folder watcher is a separate client process inside the `extraction` package, not part of the server; `python -m extraction.watcher` runs it. It reads a local folder, a dedicated folder the browser downloads into, so it runs either on the host or as the optional Compose service `watcher` (profile `watcher`), which mounts that folder. Either way it reaches the backend only through the proxy's `POST /api/v1/filings` with an `uploader` API key; under Compose that is `http://nginx/api` on the `edge` network. From its own feature it imports only the response schemas, records and error classes, never the service, repository, parser or ZIP validation, and nothing from `auth`. A change to the ingest service therefore reaches the watcher only through the HTTP contract in [API.md](../API.md#post-v1filings).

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
