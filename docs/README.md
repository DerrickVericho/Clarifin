# Documents

`docs/` is Clarifin's current specification. Code follows it until it is revised. Read this index first, then only the documents your task touches.

## Top level

| Document | Governs |
|---|---|
| [PRODUCT.md](PRODUCT.md) | Scope, services, user-facing behaviour |
| [API.md](API.md) | HTTP contract for callers: auth, CSRF, error codes, one section per endpoint. Field shapes live in the generated OpenAPI schema (`/api/openapi.json`) |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Backend packages and components, request flow, and why they are separated |
| [OPERATIONS.md](OPERATIONS.md) | Running, proxy and networks, key and user administration, configuration, verification |
| [OBSERVABILITY.md](OBSERVABILITY.md) | Logs and metrics the backend emits, and the rules for new metrics |

## `app/`: backend rules

Rules every service and process follows, whatever feature it belongs to.

| Document | Governs |
|---|---|
| [app/ERRORS.md](app/ERRORS.md) | Defining, raising, wording and handling application errors |

## `extraction/`: filings

| Document | Governs |
|---|---|
| [extraction/TAXONOMY.md](extraction/TAXONOMY.md) | How IDX XBRL packages are structured |
| [extraction/EXTRACTION_METHODOLOGY.md](extraction/EXTRACTION_METHODOLOGY.md) | Extraction rules, failure behaviour, regression digests |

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
