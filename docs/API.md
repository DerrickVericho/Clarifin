# Filing ingestion API

Service 1 accepts one issuer's IDX `inlineXBRL.zip` and returns a summary only after
the database transaction commits. Parsing is deterministic and uses no language model.

## Run locally

```powershell
uv sync
docker compose up -d db
uv run --env-file .env uvicorn main:app --app-dir src --reload
```

Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs`.
`GET /health` reports process liveness; `GET /health/db` executes `SELECT 1` and
returns 200 when ready or 503 when PostgreSQL is unavailable.

## POST /filings

Content type: `multipart/form-data`. Send exactly one field named `file`, containing
the original ZIP. No client-supplied issuer, quarter or fiscal year is needed: these
are read from the DEI. The filename and declared media type are not trusted as proof
of ZIP content.

```powershell
curl.exe -X POST http://127.0.0.1:8000/filings -F "file=@C:/path/inlineXBRL.zip;type=application/zip"
```

An archive may contain role HTML files at its root or inside one wrapper directory.
It must contain exactly one `1000000.html`. All files must belong to that one flat
package. Other file types, duplicate paths, deeper or mixed layouts, encrypted
archives, links, special files, absolute paths and traversal paths are rejected.

The service validates every member before extraction, extracts to a per-request
temporary directory, hashes sorted filenames and contents, checks for a duplicate,
parses XML, shapes the four row sets and persists them. Blocking archive/XML work
runs in the thread pool; all database work uses native asyncpg. Temporary files are
cleaned on success, duplicate, failure or cancellation.

One transaction inserts `filing`, then `role`, `fact` and `disclosure`. PostgreSQL
generates IDs and `ingested_at`. Any failure rolls the whole transaction back. The
unique source-hash constraint also arbitrates concurrent duplicate uploads.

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

An altered filing for the same issuer and period is accepted as another parent.
Identical contents in a renamed or recompressed ZIP remain a duplicate. Duration
facts describe the current year-to-date period; comparisons from prior periods are
excluded by the extraction rules.

## Errors

Ingest errors use this shape:

```json
{"error": {"code": "MISSING_DEI", "message": "Package does not contain 1000000.html"}}
```

| Status | Code | Meaning |
|---|---|---|
| 400 | `INVALID_REQUEST` | More than one multipart item was provided |
| 400 | `INVALID_ARCHIVE` | Unsafe, corrupt or ambiguous archive/package |
| 400 | `MISSING_DEI` | Required metadata file absent |
| 413 | `UPLOAD_LIMIT_EXCEEDED` | Request, compressed ZIP or extraction ceiling exceeded |
| 422 | `INVALID_FILING` | Package violates the deterministic extraction contract |
| 503 | `SERVICE_UNAVAILABLE` | Connection, timeout or temporary-storage failure |
| 500 | `INGEST_FAILED` | Unexpected failure or rejected DB insert; no partial package committed |

Missing/incorrect `file` fields use FastAPI's standard 422 request-validation
response (`detail`). Malformed multipart syntax uses FastAPI's standard 400
response. Internal exception details are logged, never returned to clients.

## Limits

All settings are positive integers, loaded at startup:

| Environment variable | Default |
|---|---|
| `UPLOAD_MAX_BYTES` | 26,214,400 bytes (25 MiB compressed ZIP) |
| `UPLOAD_MAX_UNCOMPRESSED_BYTES` | 209,715,200 bytes (200 MiB total extracted) |
| `UPLOAD_MAX_FILE_BYTES` | 26,214,400 bytes (25 MiB per extracted file) |
| `UPLOAD_MAX_FILES` | 200 archive entries, including directories |

The ASGI boundary also caps the whole request to `UPLOAD_MAX_BYTES + 65,536`
bytes for multipart overhead before multipart parsing, including requests without
Content-Length. This caps storage per request; deployments should independently
configure request timeouts and concurrent-request limits.

Bulk uploads and background jobs are outside this endpoint's contract.

## Verification

```powershell
uv run --env-file .env pytest --basetemp=.pytest_cache/filings-tests
uv run mypy src
uv run ruff check src tests
uv run ruff format --check src tests
```

Integration tests use session-local temporary tables created from `db/schema.sql`
in the real PostgreSQL container. Application tables and existing filings remain
untouched. Temporary tables disappear when the test connection closes.
