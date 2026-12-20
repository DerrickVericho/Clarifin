# HTTP API

The contract for callers of the backend: the frontend, agents and scripts. How to run the service is in [OPERATIONS.md](OPERATIONS.md); how it is built is in [ARCHITECTURE.md](ARCHITECTURE.md).

Field names and types come from the OpenAPI schema, which FastAPI generates at runtime: `/api/openapi.json`, browsable at `/api/docs`. This document covers what that schema cannot say: credentials, CSRF, error codes, redirects and limits. Each endpoint below has the same parts (Auth, Request, Response, Errors), so one endpoint can be read on its own.

## Conventions

**Base URL.** `http://127.0.0.1:8080/api` through Nginx locally. Nginx strips `/api`, so `/api/v1/filings` reaches backend `/v1/filings`. Feature endpoints are versioned under `/v1`; `/health`, `/health/db` and `/health/vllm` are not.

### Authentication

A protected endpoint takes exactly one credential:

- **API key** in the `X-API-Key` header, for machine callers (an agent, a script, curl). A key reads `clf_` followed by 43 URL-safe characters; older keys without the prefix still work. Keys are issued from a terminal (see [OPERATIONS.md](OPERATIONS.md#api-keys-and-users)).
- **Session cookie** `clarifin_session`, set by Google sign-in, for people in the browser. It is `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` (except plain `http://localhost`), and lasts `SESSION_TTL_HOURS` (default 168) from login. It is never renewed: when it ends, requests answer 401 and the person signs in again.

`Authorization: Bearer` is never accepted. A key and a cookie on the same request count as no credential. Revoking a key, changing a person's role or disabling them takes effect on the next request; a role change ends that person's sessions, so they sign in again to get the new role.

| Role | May |
|---|---|
| `user` | sign in and request reports; may not upload |
| `uploader` | upload filings |
| `admin` | upload filings, request reports and, later, administrative endpoints |

### CSRF guard

A cookie-authenticated request that is not `GET` or `HEAD` must send `X-Clarifin-CSRF: 1` and come from the app's own origin: `Sec-Fetch-Site: same-origin`, or, when the browser sends no Fetch Metadata, an `Origin` equal to the scheme and host of `GOOGLE_REDIRECT_URI` (with that unset, the fallback refuses every request). API-key requests skip the guard. There is no CORS, so the frontend must be served from the same origin as the API (Nginx `/`).

To try a write in Swagger with a session, sign in at `/api/v1/auth/google/login`, open `/api/docs` on the same host, and enter `1` for `CSRFHeader` under Authorize. Leave `X-API-Key` empty there: a key and a cookie together answer 401 on endpoints that accept both.

### Errors

Every error uses one envelope; `status_code` always matches the HTTP status:

```json
{"error": {"status_code": 400, "code": "MISSING_DEI", "message": "Package does not contain 1000000.html"}}
```

Branch on `code`, not on `message`. Messages below 500 are safe to show; 5xx messages are generic. Every backend response carries `X-Request-ID` (a caller may send its own: 1–64 ASCII letters, digits, `.`, `_` or `-`; anything else is replaced); quote it when reporting a failure.

These codes can come from any endpoint:

| Status | Code | Meaning |
|---|---|---|
| 401 | `UNAUTHENTICATED` | No credential, unknown or revoked key, unknown or ended session, a bearer token, or a key and a cookie at once. Carries `WWW-Authenticate: APIKey header="X-API-Key"`; the body never says which |
| 403 | `CSRF_REJECTED` | A cookie-authenticated write failed the CSRF guard |
| 403 | `FORBIDDEN` | The caller's role is not allowed |
| 422 | `REQUEST_VALIDATION_ERROR` | A missing or malformed field; `details` lists `field` and `message`, never the supplied value |
| 429 | `RATE_LIMITED` | Over the rate limit (below); `Retry-After: 60`, no `X-Request-ID` |
| 503 | `SERVICE_UNAVAILABLE` | The database cannot be reached to check a key, or Redis to check a session |
| 500 | `INTERNAL_ERROR` | Unexpected failure; generic message |
| any | `HTTP_<status>` | Other HTTP errors, including 404, 405 and malformed multipart |

Example validation error: `{"error":{"status_code":422,"code":"REQUEST_VALIDATION_ERROR","message":"Request validation failed","details":[{"field":"body.file","message":"Field required"}]}}`.

### Rate limits

Nginx counts per caller address, before the backend. All `/api/` requests share 10 per second with a burst of 20. `/api/v1/auth/google/` (login and callback) has its own budget of 10 per minute with a burst of 5.

## Endpoints

| Method and path | Auth |
|---|---|
| [`GET /health`](#get-health) | none |
| [`GET /health/db`](#get-healthdb) | none |
| [`GET /health/vllm`](#get-healthvllm) | none |
| [`GET /v1/auth/google/login`](#get-v1authgooglelogin) | none |
| [`GET /v1/auth/google/callback`](#get-v1authgooglecallback) | none |
| [`POST /v1/auth/logout`](#post-v1authlogout) | session cookie + CSRF |
| [`GET /v1/auth/me`](#get-v1authme) | session cookie only |
| [`POST /v1/filings`](#post-v1filings) | `uploader` or `admin`: key, or cookie + CSRF |
| [`POST /v1/report`](#post-v1report) | `user` or `admin`: session cookie + CSRF only |

### GET /health

- **Auth:** none.
- **Response:** 200 while the process is alive.

### GET /health/db

- **Auth:** none.
- **Response:** 200 when PostgreSQL answers `SELECT 1`, 503 when it does not. This returns a readiness status, not the error envelope.

### GET /health/vllm

- **Auth:** none. The backend calls vLLM with its own `VLLM_API_KEY`; the caller sends nothing.
- **Response:** `{"status": ...}`, a readiness status, not the error envelope. 200 `ok` when vLLM's `/v1/models` accepts the key and lists `VLLM_MODEL`. 503 `unavailable` when vLLM cannot be reached within 3 seconds, rejects the key or answers unreadably, and `model_missing` when it serves other models only. Checked on every call, never cached; Clarifin starts and serves everything else while vLLM is down.

### GET /v1/auth/google/login

- **Auth:** none. Navigate the browser here; do not call it with `fetch`.
- **Request:** optional query `next`, the path on this site to return to after sign-in (for example `?next=%2Fupload`). It is kept only when it starts with a single `/`, contains no `\` and no control character, and is at most 512 characters; anything else is replaced by `/` without an error. It travels inside the signed `clarifin_oauth_state` cookie.
- **Response:** 302 to Google (scope `openid email profile`, PKCE, no offline access). Sets the short-lived `clarifin_oauth_state` cookie (10 minutes).
- **Errors:** 503 when Google sign-in is not configured on the server.

### GET /v1/auth/google/callback

- **Auth:** none. Google redirects here; the frontend never calls it.
- **Response:** on success, sets `clarifin_session` and 302 to the `next` path saved at login, or to `/`. On any refusal (state mismatch, unverified email, disabled account, Google error), 302 to `/?login=failed` with no cookie; the reason is never shown.
- Any Google account with a verified email may sign in. Its first login signs it up as `user`, unless an admin registered that email with another role beforehand. Later logins match Google's account ID, so another Google account can never take over an email.

### POST /v1/auth/logout

- **Auth:** session cookie and the CSRF guard.
- **Request:** no body.
- **Response:** 204 and the cookie is cleared. Ending an already-ended session is still 204.

### GET /v1/auth/me

- **Auth:** session cookie only; an API key is not accepted.
- **Response:** 200 `{"email": "...", "role": "user" | "uploader" | "admin", "picture": "https://..." | null}`. `picture` is the Google profile photo URL saved at sign-in. It is `null` when Google sent none or it was not HTTPS, and for sessions started before photos were saved.
- **Errors:** 401 without a valid session. Use this to decide whether the person is signed in.

### POST /v1/filings

Uploads one issuer's IDX `inlineXBRL.zip` and answers after the database commits. Parsing is deterministic and uses no language model.

- **Auth:** `uploader` or `admin`, by API key, or by session cookie with the CSRF guard.
- **Request:** `multipart/form-data` with exactly one field, `file`, holding the original ZIP from IDX's [Financial and Annual Reports page](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan/). No issuer, quarter or fiscal year is sent: they are read from the filing. The filename and media type are not trusted as proof of ZIP content.

  ```powershell
  curl.exe -X POST http://127.0.0.1:8080/api/v1/filings -H "X-API-Key: <secret>" -F "file=@C:/path/inlineXBRL.zip;type=application/zip"
  ```

  The archive holds role HTML files at its root or inside one wrapper directory, including exactly one `1000000.html`, all from one flat package. Other file types, duplicate paths, deeper or mixed layouts, encrypted archives, links, special files, absolute paths and traversal paths are rejected. Default ceilings: 25 MiB compressed, 200 MiB extracted, 25 MiB per extracted file, 200 entries (configured in [OPERATIONS.md](OPERATIONS.md#upload-limits)).

- **Response:** 201 `status = "ingested"` for a new package; 200 `status = "duplicate"` when the same contents were already stored (no rows change). Both have:

  | Field | Meaning |
  |---|---|
  | `status` | `ingested` or `duplicate` |
  | `filing_id` | Stored parent ID |
  | `source_sha256` | Hash of the sorted package contents, independent of ZIP compression or wrapper |
  | `ingested_at` | Original ingestion time, also for duplicates |
  | `filing` | `ticker`, `entity_name`, `fiscal_year`, `quarter` from the filing |
  | `stored` | Stored counts: `roles`, `numeric_facts`, `disclosures` |
  | `warnings` | Extraction warnings; empty for a clean run |

  A changed filing for the same issuer and period is stored as another parent; the same contents renamed or recompressed stay a duplicate. Duration facts cover the current year-to-date period; comparisons from prior periods are excluded by the extraction rules.

- **Errors** (besides the shared codes above). Any failure stores nothing:

  | Status | Code | Meaning |
  |---|---|---|
  | 400 | `INVALID_REQUEST` | More than one multipart item |
  | 400 | `INVALID_ARCHIVE` | Unsafe, corrupt or ambiguous archive or package |
  | 400 | `MISSING_DEI` | Required metadata file absent |
  | 413 | `UPLOAD_LIMIT_EXCEEDED` | Request, compressed ZIP or extraction ceiling exceeded |
  | 422 | `INVALID_FILING` | Package violates the deterministic extraction contract |
  | 422 | `REQUEST_VALIDATION_ERROR` | Missing or misnamed `file` field |
  | 503 | `SERVICE_UNAVAILABLE` | Database unavailable (unreachable, closed connection, pool timeout, or a connection, resource or shutdown error), or temporary storage full; retry later |
  | 500 | `INGEST_FAILED` | Any other failure, including other OS or database errors |

Bulk uploads and background jobs are outside this endpoint's contract.

### POST /v1/report

Answers a free-text report request with a PDF. **The PDF is a placeholder for now:** it shows the issuer, the requested years, which of them are available or missing, and web context about the issuer; it holds no filed figures or analysis yet.

The request is resolved first: it reads which issuer and which fiscal years a free-text report request asks for. A language model reads the sentence and may only pick an issuer that the issuer search returned from stored filings; the years are computed in code from those filings, never by the model.

The web context covers two topics, the company's profile and its key risks, in English. Each statement carries the number of its source, and the sources are listed at the end with site, access date and URL. A statement is printed only when its source is a page the search returned and every number it writes in digits appears on that page; this does not prove that the page itself is right.

Web context never fails the request. When the search or the model that writes it is unavailable or too slow, the answer is still 200 and the PDF says "Web information is not available."; when nothing passes the check it says "No verified web information was found.". `WEB_SEARCH_UNAVAILABLE` therefore appears only in the server's log, never in a response. Expect the first request for an issuer to take longer than later ones, which reuse the search results.

- **Auth:** `user` or `admin`, by session cookie with the CSRF guard only: a signed-in person must make the request. An API key answers 401, an `uploader` session 403.
- **Request:** JSON `{"text": "..."}`, 1–500 characters.

  From the signed-in app's own page (for example the browser console on `http://localhost:8080`):

  ```js
  const response = await fetch("/api/v1/report", {method: "POST", headers: {"Content-Type": "application/json", "X-Clarifin-CSRF": "1"}, body: JSON.stringify({text: "Buat report untuk bank mandiri selama 5 tahun"})})
  window.open(URL.createObjectURL(await response.blob()))
  ```

- **Response:** 200 `application/pdf`, sent as a download named `<TICKER>_<first year>-<last year>.pdf`. An explicit range is used as given; otherwise the years are the stated count (default 5) ending at the latest annual (Q4) filing. Years without an annual filing are listed in the PDF as missing, not answered as an error. A filing newer than the latest annual one (for example 2026 Q3 after FY2025) is named as the latest interim and never counts as a full year. Errors are JSON, so check the status before reading the body as a file.

- **Errors** (besides the shared codes above):

  | Status | Code | Meaning |
  |---|---|---|
  | 404 | `ISSUER_NOT_FOUND` | No stored issuer matches; upload its filing first |
  | 409 | `AMBIGUOUS_ISSUER` | Several issuers match; the message lists `TICKER — name` for each |
  | 422 | `NOT_A_REPORT_REQUEST` | The text does not ask for a company report |
  | 422 | `NO_ANNUAL_FILING` | No year range was given and the issuer has no annual filing to count back from |
  | 422 | `REQUEST_VALIDATION_ERROR` | Missing, empty or over-long `text` |
  | 503 | `LLM_UNAVAILABLE` | The model that reads the request is unreachable, answered in the wrong shape, kept calling tools, or chose an issuer the search never returned |
  | 503 | `SERVICE_UNAVAILABLE` | The application's resources are not ready |
