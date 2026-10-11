# AGENTS.md

Clarifin turns Indonesian issuers' XBRL filings from IDX into equity research reports.

**Governing principle:** numbers never come from a language model. Figures are parsed
from filings and computed in code; models only read and write prose. See `docs/PRODUCT.md`.

## Documents

`docs/` is the specification. Code follows it.

| Document | Governs |
|---|---|
| `docs/PRODUCT.md` | Scope, services, user-facing behaviour |
| `docs/TAXONOMY.md` | How IDX XBRL packages are structured |
| `docs/EXTRACTION_METHODOLOGY.md` | Extraction rules, failure behaviour, regression digests |
| `docs/SCHEMA.md` | Reasoning behind the schema |
| `db/schema.sql` | The schema itself. Wins over any DDL quoted in `SCHEMA.md` |

## Commands

```bash
uv sync                                  # install, including dev tools
docker compose up -d db                  # Postgres on 127.0.0.1:${POSTGRES_PORT}
uv run pytest                            # needs the db container running
uv run mypy src
uv run ruff check src && uv run ruff format --check src
```

## Code rules

1. **No issuer-specific logic.** Code in `src/` never hardcodes or branches on a ticker,
   issuer name, or a value from one particular filing. Examples in docstrings and comments
   are generic. Tests and `data-sample/` may reference the sampled issuers; `docs/` may
   quote measured results.

2. **Explicit types, no `Any`.** Every signature is annotated. Structured data is a
   dataclass or Pydantic model, never a bare `dict`. `mypy` (strict) and `ruff` must pass.

3. **Every behaviour has a test.** Public functions and flows are tested directly. Private
   helpers (`_name`) are tested through their callers. A bug fix starts with a failing test
   that reproduces it.

4. **Importing a module runs nothing.** No I/O, computation or printing at module level;
   constants are fine. Group functions by module, not by class. Use a class only to carry
   shared state or data. Extract identical logic on its second occurrence; wait for a third
   before merging code that only looks similar.

5. **Docstrings say what; docs say why.** Every function except tests has a Google-style
   docstring: one-sentence purpose, `Args`, `Returns`, `Raises`. Do not repeat types that the
   signature already states. Long design reasoning goes in `docs/`, referenced by section.

6. **Keep docs in sync.** A change to behaviour or contract (schema, extraction rules,
   failure handling, API, filing identity) updates the relevant document in the same commit.
   If code and docs disagree, stop and ask which is correct. Never silently align one to
   the other.

7. **Money and quantities are `Decimal`, never `float`.**

8. **Reject bad input by raising a specific exception, never with `assert`.** Asserts are
   stripped under `python -O`.

## Testing

- Tests run against the real Postgres container. Do not mock repositories: the schema's
  `CHECK` constraints are part of what is being tested.
- Never delete, skip or loosen a failing test to make the suite pass.

## Git

- Conventional Commits: `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`.
- Commit each completed step. Do not leave working code uncommitted.
- Never commit on main branch, always use or create alternative branch
- Never commit `.env` or any secret.

## Definition of done

`pytest`, `mypy` and `ruff` all pass, and documents are updated if behaviour changed.

## Working as an agent

**Proceed without asking:** writing and editing code and tests, running commands, fixing
errors, and refactoring that keeps behaviour unchanged.

**Stop and ask** (architectural decisions):
- Adding or removing a dependency
- Changing `db/schema.sql`
- Adding a feature package or layer, or changing the import direction
- Changing a contract: HTTP API, filing identity hash, expected regression digests
- Code and docs disagree
- Irreversible or outward-facing actions: `docker compose down -v`, dropping or truncating
  data, `git push`, `git commit`

**Never:** commit secrets, edit `data-sample/`, or weaken a database constraint to make
code pass.
