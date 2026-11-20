# AGENTS.md

Clarifin turns Indonesian issuers' XBRL filings from IDX into equity research reports.

**Governing principle:** numbers never come from a language model. Figures are parsed
from filings and computed in code; models only read and write prose. See `docs/PRODUCT.md`.

## Documents

`docs/` is the current specification. Code follows it until it is revised. All project
documents and agent rules, including this file, are tentative working agreements: they
may change as the project evolves when context and needs justify it. Update the relevant
documents and rules alongside the code; do not treat an outdated rule as permanent or
silently let code and documentation diverge.

| Document | Governs |
|---|---|
| `docs/PRODUCT.md` | Scope, services, user-facing behaviour |
| `docs/TAXONOMY.md` | How IDX XBRL packages are structured |
| `docs/EXTRACTION_METHODOLOGY.md` | Extraction rules, failure behaviour, regression digests |
| `docs/schema/SCHEMA.md` | Tables by scope, their relations, and how the schema changes |
| `docs/schema/<SCOPE>.md` | Columns of one scope (e.g. `FILINGS.md`): type, meaning, real rows, traps |
| `docs/API.md` | HTTP contract for callers: auth, CSRF, error codes, one section per endpoint. Field shapes live in the generated OpenAPI schema (`/api/openapi.json`) |
| `docs/OPERATIONS.md` | Running, proxy and networks, key and user administration, configuration, verification |
| `docs/ARCHITECTURE.md` | Backend composition, request flow, exception design, file responsibilities |
| `docs/OBSERVABILITY.md` | Logs and metrics the backend emits, and the rules for new metrics |
| `db/migrations/` | Schema changes, applied by Alembic. Wins over any column detail in `docs/schema/` |
| `db/schema.sql` | Generated from the migrations; never edited by hand |

## Commands

```bash
uv sync                                  # install, including dev tools
git config core.hooksPath .githooks      # once per clone: run the CI checks before each push
docker compose up -d db                  # Postgres on 127.0.0.1:${POSTGRES_PORT}
uv run alembic upgrade head              # apply migrations to the local database
uv run alembic upgrade head --sql > db/schema.sql   # regenerate after a migration (Git Bash)
uv run pytest                            # needs the db container running
uv run mypy src
uv run ruff check src && uv run ruff format --check src
```

## Code rules

1. **No issuer-specific logic.** Code in `src/` never hardcodes or branches on a ticker,
   issuer name, or a value from one particular filing. Examples in docstrings and comments
   are generic. Tests and `data-test/` may reference the sampled issuer; `docs/` may
   quote measured results.

2. **Explicit types, no `Any`.** Every signature is annotated. Domain records use a
   dataclass or Pydantic model, never a bare `dict`; ordered SQL parameter rows use
   named fixed-length tuple types. `mypy` (strict) and `ruff` must pass.

3. **Every behaviour has a test.** Public functions and flows are tested directly. Private
   helpers (`_name`) are tested through their callers. A bug fix starts with a failing test
   that reproduces it.

4. **Importing a module runs nothing.** No I/O, computation or printing at module level;
   constants are fine. Group functions by module, not by class. Use a class only to carry
   shared state or data. Extract identical logic on its second occurrence; wait for a third
   before merging code that only looks similar.

5. **One-line function docstrings.** Every function except tests has one short docstring
   sentence describing its task. Do not add `Args`, `Returns`, or `Raises` sections; express
   input and output types precisely in the signature. When a returned record has a known
   shape or column order, define and use a named type for it instead of `tuple[object, ...]`.
   Long design reasoning goes in `docs/`.

6. **Keep docs in sync.** A change to behaviour or contract (schema, extraction rules,
   failure handling, API, filing identity) updates the relevant document in the same commit.
   If code and docs disagree, stop and ask which is correct. Never silently align one to
   the other.

7. **Money and quantities are `Decimal`, never `float`.**

8. **Reject bad input by raising a specific exception, never with `assert`.** Asserts are
   stripped under `python -O`.

9. **Keep code minimal and cohesive.** Follow clean-code principles without adding
   abstractions, classes, helpers, or files that do not serve a clear need. Place code in
   the folder whose domain or feature context it belongs to, and keep related work
   together unless separate responsibilities make a split useful.

10. **Use blank lines to show logical steps.** Within a function, separate distinct
    stages such as validation, calculation, side effects, and return with one blank line.
    Keep tightly related statements together; do not put a blank line after every line.
    Apply the same care to constants, classes, and functions so code does not read as one
    dense block. Passing `ruff format` is the baseline, not a substitute for readable
    grouping.

## Testing

- Tests run against the real Postgres container. Do not mock repositories: the schema's
  `CHECK` constraints are part of what is being tested.
- Never delete, skip or loosen a failing test to make the suite pass.

## Git

- Conventional Commits: `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`.
- Commit each completed step. Do not leave working code uncommitted.
- Never commit on `main`.
- Never commit `.env` or any secret.

## Definition of done

`pytest`, `mypy` and `ruff` all pass, and documents are updated if behaviour changed.

## Working as an agent

**Proceed without asking:** writing and editing code and tests, running commands, fixing
errors, and refactoring that keeps behaviour unchanged.

**Stop and ask** (architectural decisions):
- If a branch change is needed, ask the user to create or select and check out the
  branch. Agents do not create or switch branches; wait for the user's confirmation.
- Adding or removing a dependency
- Adding a migration or changing `db/schema.sql`
- Adding a feature package or layer, or changing the import direction
- Changing a contract: HTTP API, filing identity hash, expected regression digests
- Code and docs disagree, or code and `PLAN.md` / the Eraser diagrams disagree
- Irreversible or outward-facing actions: `docker compose down -v`, dropping or truncating
  data, `git push`, `git commit`

**Never:** commit secrets, edit `data-sample/`, or weaken a database constraint to make
code pass.
