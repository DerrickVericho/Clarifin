# AGENTS.md — extraction

Service 1: turns one IDX `inlineXBRL.zip` into rows in `filing`, `role`, `fact` and
`disclosure`. The root `AGENTS.md` still applies; this file adds what is specific here.

**Specification:** `docs/extraction/EXTRACTION_METHODOLOGY.md`. Read the section you are touching before
changing parser behaviour. Section numbers below refer to that document.
**Reference implementation:** `notebook/extract_bbca.ipynb`, which the code here is ported from.

## Structure

| Path | Does | Never |
|---|---|---|
| `parser/` | Typed extraction from package files | Database, HTTP |
| `parser/extract.py` | Read DEI metadata, extract role facts and assemble a package | Database, HTTP |
| `parser/models.py` | Typed records for parser output and diagnostics | Database, HTTP |
| `parser/hashing.py` | Compute content identity and regression digest | XML parsing, HTTP |
| `errors.py` | Extraction-specific `AppException` classes with stable codes, HTTP statuses and safe messages; also one stop exception per API answer that halts the watcher (401, 403, 404, 502 for anything else) | Database, FastAPI imports, response serialization |
| `validation.py` | Validate ZIP safety, enforce limits and extract a flat package | Filing parsing, database, HTTP |
| `records.py` | Typed persistence inputs, stored result and watched-file stamps | HTTP serialization |
| `router.py` | Inject the application resources, build `ExtractionService`, check the multipart request carries one `file` field, close the upload and serialize the result | ZIP and filing rules, SQL |
| `schemas.py` | Pydantic models for the filing success response and the watcher's failure note | Logic |
| `services.py` | Ingest the ZIP stream, translate infrastructure failures, shape child records and commit one transaction | HTTP, raw SQL |
| `repositories.py` | `FilingRepository` holds the session factory and SQL for the four tables; the service supplies each session. Methods name the fact returned, not a decision | HTTP, business rules, model definitions |
| `watcher/` | Folder watcher, a separate client process that uploads through the HTTP API | Database, parser, services, repositories, validation |
| `watcher/__main__.py` | Entry point for `python -m extraction.watcher`: settings, HTTP client, exit code | Folder or file logic |
| `watcher/folder.py` | `FolderWatcher` polls a folder, calls the upload endpoint with an API key and files each ZIP by the answer; its tables name every status the endpoint answers | Settings, process exit |
| `watcher/files.py` | File helpers for the watcher: stamp, list, name and move ZIPs, and log a retry | Database, HTTP |

This feature imports from `shared`; nothing in `shared` imports from here.
`shared.exceptions.errors.AppException` is the base for all Extraction errors. Each class
declares its own code, status and safe message, so `shared` never lists this feature's
codes. The global handlers and error response schema live in
`shared.exceptions.exception_handlers`; the shared upload middleware uses its response
builder directly before FastAPI's handler can run.
The shared middleware owns the raw request-body limit; this feature still enforces the ZIP
limits after the upload is accepted. Both raise the one shared `UploadLimitException`.
The limit values come from `shared.config.settings.UploadSettings`, the one place
configuration is read.
Multipart form validation belongs to `router.py`, the only module here that serves HTTP;
`validation.py` checks the ZIP's content, paths and resource limits after the upload is
accepted. The router also rejects the upload with `IngestUnavailableException` when the
application has no resources (`shared.resources.get_resources` returns nothing). Authentication
(`auth.dependencies.require_role`) runs first and needs the database, so without resources it
already answers 503 before any multipart or validation error. `ExtractionService` therefore always owns a
repository and never signals missing infrastructure through an I/O error.
Only SQLAlchemy table mappings live in `shared/models/financial_report.py`.
Parser records stay in `parser/models.py`, persistence records in `records.py`,
and HTTP schemas in `schemas.py`.

## Rules

1. **No language model anywhere in this feature.** Extraction is parsing, not interpretation.
2. **Sector-agnostic.** No code path depends on entry point, sector or issuer. No allowlist of
   roles, no whitelist of concepts. The three rules (§3) are the only filters; adding a filter
   is an architectural decision.
3. **Parse role files with the XML parser, never the HTML parser** (§4 step 1). The HTML parser
   lowercases `contextRef` and `unitRef`, and every lookup then silently returns `None`.
4. **The sign comes from the `sign` attribute, not the text** (§5 step 5). `value` is computed
   in Python; the `CHECK` on `fact.value` verifies it.
5. **No pandas in the ingest path.** It turns `None` into `'nan'`, which Postgres stores as text.
6. **Failure behaviour follows §9.** Abort means raising an exception that rejects the whole
   package. Warn means appending to `warnings` and continuing. A new failure condition is
   added to the §9 table in the same commit.
7. **Never import partially.** One transaction per package, inserted in the order in §8. Never
   send `id` or `ingested_at`.
8. **Identity is `source_sha256`** (§10). A re-upload is a no-op, not an error. A revised filing
   for a stored period becomes a new row; never update or delete an existing filing (§11).
9. **Uploaded zips are untrusted.** Enforce size and file-count limits and reject absolute paths
   and `..` entries before extracting anything.
10. **Porting must not change the output.** `digest(facts)` for the checked-in
    `data-test/BBCAXBRL.zip` package must match the BBCA value in §10. A digest
    that moves is a behaviour change: stop and ask. If the change is intended,
    update the §10 value in the same commit and explain why.

## Tests

- Parser tests need no database and use the one package in `data-test/`.
- Upload variants are built at test time from that package. Keep `data-test/` to
  one filing archive; do not copy additional issuer packages into it.
- Ingest tests cover a re-upload, a revised filing, and a rollback when a constraint rejects a row.
