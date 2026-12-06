# Documents

`docs/` is Clarifin's current specification. Code follows it until it is revised. Read this index first, then only the documents your task touches.

## Top level

| Document | Governs |
|---|---|
| [PRODUCT.md](PRODUCT.md) | Scope, services, user-facing behaviour |
| [API.md](API.md) | HTTP contract for callers: auth, CSRF, error codes, one section per endpoint. Field shapes live in the generated OpenAPI schema (`/api/openapi.json`) |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Clarifin as a whole: the three repositories, frontend, backend, proxy, data stores, observability, third parties, deployment and security |
| [OPERATIONS.md](OPERATIONS.md) | Running, proxy and networks, key and user administration, configuration, verification |
| [OBSERVABILITY.md](OBSERVABILITY.md) | What every part of Clarifin emits for monitoring, container logs, the Nginx access log, and how it reaches the collection stack |

## `app/`: backend rules

Rules every service and process follows, whatever feature it belongs to.

| Document | Governs |
|---|---|
| [app/AUTH.md](app/AUTH.md) | Credentials, roles, Google sign-in and sessions, and the rules for protecting an endpoint |
| [app/ERRORS.md](app/ERRORS.md) | Defining, raising, wording and handling application errors, and how the handlers are wired |
| [app/TELEMETRY.md](app/TELEMETRY.md) | Backend logs and metrics: configuration, every event, field and metric, and the rules for adding one |
| [app/TESTS.md](app/TESTS.md) | Test principles, layout and isolation, what each kind covers, the minimum per change, and where checks run |

## `extraction/`: filings

| Document | Governs |
|---|---|
| [extraction/TAXONOMY.md](extraction/TAXONOMY.md) | How IDX XBRL packages are structured |
| [extraction/EXTRACTION_METHODOLOGY.md](extraction/EXTRACTION_METHODOLOGY.md) | Extraction rules, failure behaviour, regression digests |
| [extraction/INGEST.md](extraction/INGEST.md) | The upload request path from proxy to PostgreSQL, and the folder watcher's answer-by-answer behaviour |

## `schema/`: database

| Document | Governs |
|---|---|
| [schema/SCHEMA.md](schema/SCHEMA.md) | Tables by scope, their relations, and how the schema changes |
| `schema/<SCOPE>.md` | Columns of one scope (e.g. [schema/FILINGS.md](schema/FILINGS.md)): type, meaning, real rows, traps |

## Outside `docs/`

| Path | Governs |
|---|---|
| `db/migrations/` | Schema changes, applied by Alembic. Wins over any column detail in `schema/` |
| `db/schema.sql` | Generated from the migrations; never edited by hand |
