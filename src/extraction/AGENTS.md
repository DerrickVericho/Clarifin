# AGENTS.md — extraction

Service 1: turns one IDX `inlineXBRL.zip` into rows in `filing`, `role`, `fact` and
`disclosure`. The root `AGENTS.md` still applies; this file adds what is specific here.

**Specification:** `docs/EXTRACTION_METHODOLOGY.md`. Read the section you are touching before
changing parser behaviour. Section numbers below refer to that document.
**Reference implementation:** `notebook/extract_bbca.ipynb`, which the code here is ported from.

## Structure

| Path | Does | Never |
|---|---|---|
| `parser/` | Parsing and shaping: package directory in, dataclasses out | Database, HTTP |
| `router.py` | HTTP endpoint for uploading a package; calls a service | Business logic, SQL |
| `schemas.py` | Pydantic models for the HTTP request and response | Logic |
| `services.py` | The ingest flow, its decisions and its transaction boundary | SQL |
| `repositories.py` | SQL for the four tables. Methods name the fact returned, not a decision | HTTP, business rules |

This feature imports from `shared`; nothing in `shared` imports from here.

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
10. **Porting must not change the output.** `digest(facts)` for every package in `data-sample/`
    must match the table in §10. A digest that moves is a behaviour change: stop and ask. If
    the change is intended, update the §10 table in the same commit and explain why.

## Tests

- Parser tests need no database and run every package in `data-sample/`.
- Zip fixtures are built at test time from `data-sample/`. Never commit zip files.
- Ingest tests cover a re-upload, a revised filing, and a rollback when a constraint rejects a row.
