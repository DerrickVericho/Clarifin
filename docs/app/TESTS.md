# Tests

How the backend is tested and the rules every test follows, whatever feature it belongs to.

## 1. Principles

1. **Every behaviour has a test.** Public functions and flows are tested directly; private helpers (`_name`) are tested through their callers.
2. **A bug fix starts with a failing test** that reproduces the bug, committed with the fix.
3. **Real stores, not mocks.** Tests run against the real PostgreSQL and Redis containers. Repositories are never mocked, because the schema's `CHECK` constraints are part of what is being tested.
4. **Only what lies outside the system is replaced,** and only at one seam: Google through the `google_verifier` dependency, the proxy's answers to the folder watcher through an HTTP mock transport. Never a library's internals.
5. **A missing store fails the test, never skips it.** An unreachable PostgreSQL stops the test with a message naming the command that starts it.
6. **A failing test is never deleted, skipped or loosened** to make the suite pass.

## 2. Layout and isolation

- The test tree mirrors the package layout of the source tree; tests of the whole application (startup, readiness, migrations) sit at its root.
- Integration tests create temporary copies of the tables from the generated schema on one connection. They shadow the real tables and vanish when the connection closes, so tests never touch application data.
- Settings are hermetic: an autouse fixture removes the variables a test could inherit from the shell and stops reading `.env`, except the database and Redis URLs that integration tests need. A test that needs a setting constructs the settings class itself.
- Tests build the app with the same `create_app` factory as production and replace its resources.
- The one checked-in filing archive is extracted once per test session by a shared fixture.

## 3. What each kind covers

- **Parser:** extraction and the regression digest from the checked-in filing archive, with no database.
- **ZIP validation:** unsafe archive rejection.
- **Ingest:** the HTTP API and real PostgreSQL persistence, duplicate handling, revisions, rollback and cleanup, using the same archive.
- **Auth:** API keys, users, Google sign-in and sessions against PostgreSQL and Redis, with Google replaced.
- **Request boundary and exceptions:** the standalone middleware, the shared response serializer, class metadata, handler registration, safe messages, and one status per error code.
- **Telemetry:** the JSON log format and request correlation, and every metric read back through an in-memory reader.
- **Folder watcher:** single files against the real application and PostgreSQL with the same archive, a mock transport for the proxy's answers and the poll loop, the `done/`, `failed/` and exit outcomes, and that a file still growing or changed since it was listed is left alone.
- **Application:** startup, readiness, settings validation, and that the migrations, the table mappings and the generated schema stay in step, downgrade included.

## 4. Minimum per change

- **A new error class:** a test raises it and asserts its `code` and status.
- **A new protected endpoint:** no credential (401), a role that is not allowed (403), each allowed role (passes), and, when it accepts the cookie and is not `GET` or `HEAD`, a write without the CSRF header (403).
- **A new metric:** a test reads it back through `InMemoryMetricReader`.
- **A migration:** the generated schema is regenerated and the table mappings updated, so the application test that keeps them in step passes.

## 5. Where they run

The same checks run in three places: by hand, in the pre-push hook, and in CI on every push to `main` or `feat/**` and every pull request to `main`. Each runs Ruff (lint and format), mypy and pytest; CI provides PostgreSQL and Redis as service containers. A separate weekly job audits the locked dependencies for known advisories, and runs at once when the lockfile changes.
