# Clarifin - Clarify Your Financial Statement

---

Upload IDX XBRL filings with `POST /v1/filings`; parsing and persistence are deterministic.
See [API setup and usage](docs/API.md) and [product scope](docs/PRODUCT.md).

Run the backend and PostgreSQL without a local Python process:

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

Open `http://127.0.0.1:8080/api/docs` after the containers become healthy.

## Filing data for tests

`data-test/BBCAXBRL.zip` is the single checked-in IDX filing fixture. It contains
the 23 HTML files from the BBCA Q2 2026 package and is used by parser and ingest
tests. Its ZIP SHA-256 is
`9fddc5d63d094945b97b91cd8fb257a60956aa122216afdc15b18cce72eab8b6`.
The tests extract it into a temporary directory, so CI needs no filing download.

The seven-filing measurements in `docs/EXTRACTION_METHODOLOGY.md` are historical
research results; only BBCA is an automated regression fixture. `data-sample/`
remains ignored by Git and is not required to run the test suite.

## Continuous integration

`.github/workflows/ci.yml` runs Ruff, mypy and pytest with disposable PostgreSQL
and Redis services, then builds the backend Docker image without publishing it. It runs on pull
requests to `main`, pushes to `main` or `feat/**`, and manual workflow runs. The
checked-in BBCA archive makes the tests independent of local `data-sample/` files
and live IDX downloads.

To block merges until CI passes, protect `main` in GitHub and require the `tests`
status check. Require a pull request as well if direct pushes to `main` should be
blocked: a `push` workflow runs after the push, not before it. For a local check
before pushing a branch, run the verification commands in [API.md](docs/API.md#verification).
