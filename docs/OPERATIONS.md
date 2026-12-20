# Operations

How to run, configure and administer the backend. The HTTP contract is in [API.md](API.md); the code structure is in [ARCHITECTURE.md](ARCHITECTURE.md); logs and metrics are in [OBSERVABILITY.md](OBSERVABILITY.md).

## Run with Docker Compose

```powershell
Copy-Item .env.example .env
docker compose up -d --build
docker compose ps
```

The backend defaults to `APP_ENV=PROD` under Compose and then refuses to start with a default database password. `.env.example` sets `APP_ENV=DEV`; a production `.env` must set a real `POSTGRES_PASSWORD`. Non-secret tuning comes from the committed `config.env`, which Compose passes to the `backend` and `watcher` containers; after editing it, `docker compose up -d backend` (and `watcher`) recreates them with the new values, no rebuild needed.

Rebuild after source or dependency changes:

```powershell
docker compose up -d --build backend
docker compose logs -f backend
```

The backend container applies Alembic migrations (`db/migrations/`) before Uvicorn starts. `GET /health` is its Docker health check.

## Proxy and networks

The Nginx container listens at `http://127.0.0.1:8080` by default; set `NGINX_PORT` to change its local host port. It routes `/api/` to the backend after removing that prefix. The backend uses `/api` as its ASGI root path (`--root-path /api`) so the interactive docs at `/api/docs` load their schema, `/api/openapi.json`, through the proxy. The `/` route goes to the `frontend` container, a Next.js server on port 80 that the frontend repository's own Compose file starts on the `clarifin-edge` network. That Compose file joins the network by name, so keep the name. While `frontend` is not running, `/` returns 502 without preventing Nginx from starting. The current proxy is local HTTP only.

The proxy accepts bodies up to 26 MiB; increase that ceiling alongside the application upload limits (below) if those limits change. Nginx mounts `nginx/nginx.conf`, `nginx/conf.d/` and `nginx/snippets/` read-only.

**Security headers.** Every response through Nginx, the API's and the frontend's, error responses included, carries `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` and `Content-Security-Policy: frame-ancestors 'none'`. Neither the backend nor the frontend sets them. They live in `nginx/snippets/security-headers.conf`, included at server level and again in every `location` that has its own `add_header` (today `@rate_limited`), because Nginx drops the inherited headers in such a block. HSTS joins them once the proxy serves HTTPS.

Compose uses two networks. `edge` (Docker name `clarifin-edge`) holds Nginx and the backend; `clarifin` holds the backend, PostgreSQL and the observability stack. Only the backend joins both, so Nginx cannot reach PostgreSQL directly. The backend listens on port 8000 only inside these networks; no backend port is published to the host. Nginx reaches it by the `backend` service name. Nginx overwrites `X-Forwarded-For` with the caller's address, and uvicorn runs with `--forwarded-allow-ips "*"` so `client_ip` is the caller rather than the Nginx container. Trusting every peer is safe only while port 8000 stays unpublished; publishing it would let any client forge `client_ip`.

**Rate limits.** The budgets are in [API.md](API.md#rate-limits). The counters live in each Nginx process's shared memory, so they hold for one Nginx container; several containers would each count separately. The address is the TCP peer, so a load balancer in front of Nginx would put every caller in one bucket until `real_ip` is configured. A 429 never reaches the backend, so it has no backend log line.

## API keys and users

Keys and roles are managed from a terminal, never over HTTP. A key's secret is printed once at creation and never stored; the database keeps only its SHA-256 (see [schema/AUTH.md](schema/AUTH.md)). Inside Compose:

```bash
docker compose exec -e PYTHONPATH=src backend python -m auth.cli create agent-upload --role uploader
docker compose exec -e PYTHONPATH=src backend python -m auth.cli list
docker compose exec -e PYTHONPATH=src backend python -m auth.cli revoke agent-upload
```

From the host (Git Bash), against the database in `.env`: `PYTHONPATH=src uv run python -m auth.cli list`.

People sign up through Google as `user`. Raising a role is manual. `role` and `disable` also end every active session of that person at once, because a session carries the role it started with. `add` registers an email with a role before its first login, so that person starts with it:

```bash
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user list
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user role analyst@example.com --role uploader
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user add analyst@example.com --role admin
docker compose exec -e PYTHONPATH=src backend python -m auth.cli user disable analyst@example.com
```

## Folder watcher

The watcher uploads every finished `inlineXBRL.zip` that lands in one folder; its behaviour is in [ARCHITECTURE.md](ARCHITECTURE.md#folder-watcher). It runs either as the optional Compose service `watcher` or on the host. Once:

1. Issue it its own key: `docker compose exec -e PYTHONPATH=src backend python -m auth.cli create folder-watcher --role uploader`.
2. Put the printed secret in `.env` as `INGEST_API_KEY`. Pick a dedicated folder, not the general Downloads folder: every ZIP in it is uploaded and moved, so an unrelated archive would end up in `failed/`. Point the browser's download location (or its "ask where to save" prompt) at it.

Set the folder as `INGEST_WATCH_DIR` in `.env` (for example `C:/Users/<you>/Downloads/filings`); both ways below use it.

**Under Compose.** The folder is mounted at `/watch`, which the container sees as its `INGEST_WATCH_DIR`, and the service reaches the API at `http://nginx/api`, so `INGEST_API_URL` is not used there. The service has the profile `watcher`, so a plain `docker compose up` leaves it out. Start it, together with what it needs, with:

```powershell
docker compose --profile watcher up -d --build watcher
docker compose logs -f watcher
```

Set `COMPOSE_PROFILES=watcher` in `.env` to include it in every `docker compose up`. `docker compose stop watcher` stops it. It restarts at most three times after a non-zero exit (`restart: on-failure:3`) and then stays down: the process never exits on a passing failure, which it retries in place, so an exit means a missing setting or a refused key that a restart cannot fix. After fixing `.env`, run `docker compose up -d watcher`; `docker compose restart` keeps the old environment. Left unset, `INGEST_WATCH_DIR` falls back to `data/watch` in the repository, which git ignores.

**On the host.** Start it (Git Bash) and leave it running while you download:

```bash
PYTHONPATH=src uv run python -m extraction.watcher
```

Stop it with Ctrl+C. Uploaded files collect in `done/` inside the watched folder, rejected ones in `failed/` beside a `.json` note with the reason. A file left in the watched folder is retried on the next poll. The `watcher_stopped` log names why it exited: `WATCHER_UNAUTHENTICATED` (401) means the key is missing or revoked and `WATCHER_FORBIDDEN` (403) that it lacks the `uploader` role, so issue a new one; `WATCHER_API_NOT_FOUND` (404) or `WATCHER_UNEXPECTED_ANSWER` usually means `INGEST_API_URL` does not point at the API. A missing or invalid setting also stops it, at startup.

## Configuration

Every environment variable the application reads is declared in `src/shared/config/settings.py`, grouped as `AppSettings`, `DatabaseSettings`, `RedisSettings`, `AuthSettings`, `UploadSettings`, `IngestSettings`, `TelemetrySettings`, `LangfuseSettings`, `WebSearchSettings`, plus `VLLMSettings`, `GeminiSettings` and `LLMRoutingSettings` in `src/shared/config/llm.py`, grouped there as `LLMSettings`; each field is named after its variable. Every group inherits `EnvSettings` from `src/shared/config/env.py`, the only place setting files are loaded: first `config.env`, then `.env`, both at the repository root whatever the working directory; a missing file is ignored. Precedence: process environment > `.env` > `config.env` > code default. `config.env` is committed and holds only non-secret values that every machine shares (pool sizes, upload limits, session TTL, poll interval, LLM provider, models and timeouts); `.env` holds secrets and machine- or environment-specific values. A line in `.env` for a key in `config.env` overrides it on that machine only: Compose does not pass it to the containers, so in Docker change `config.env` instead. How the settings reach the code is in [ARCHITECTURE.md](ARCHITECTURE.md#settings).

- `DATABASE_URL` and `POSTGRES_PASSWORD` are secrets: their values are masked in `repr`, logs and tracebacks, and only the DSN passed to the database engine contains them. With `APP_ENV=PROD` the application refuses to start while the database password is a well-known default (`clarifin`, the code default, or `postgres`, the Compose fallback).
- `REDIS_URL` (default `redis://:clarifin@127.0.0.1:6379/0`; Compose points it at the `redis` service) is a secret too, and PROD refuses it while its password is `clarifin` or empty. Redis holds active browser sessions and cached [web search results](#web-search); the client connects on first use, so the API starts without Redis and only cookie requests answer 503.
- `AuthSettings` holds `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (a secret), `GOOGLE_REDIRECT_URI` (required, no default; locally `http://localhost:8080/api/v1/auth/google/callback`, and it must match the Google console exactly), `OAUTH_STATE_SECRET` (signs the OAuth state cookie; unset means random per process, which suits one worker), `SESSION_TTL_HOURS` (default 168) and `SESSION_COOKIE_SECURE` (set `false` only for plain `http://localhost`).
- `APP_ENV=DEV` logs at DEBUG, `APP_ENV=PROD` at INFO. Metrics are exported when `OTEL_EXPORTER_OTLP_ENDPOINT` is set; see [OBSERVABILITY.md](OBSERVABILITY.md).
- `LangfuseSettings` holds where language-model traces go: `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` (a secret) in `.env`, both or neither (one without the other stops start-up; neither means no tracing), and `LANGFUSE_BASE_URL`, also in `.env` (empty means `https://cloud.langfuse.com`), which must be the Langfuse region or self-hosted server that issued the key. Compose passes all three to the backend; create the key with the `Application` permission. What is traced is in [OBSERVABILITY.md](OBSERVABILITY.md#traces).
- `IngestSettings` holds the folder watcher's variables and sits outside the root `Settings`, so the server never needs them. The watcher also reads the server's `APP_ENV` and `UPLOAD_MAX_BYTES`, which have defaults. Its own are `INGEST_API_URL` (default `http://127.0.0.1:8080/api`, the proxy), `INGEST_API_KEY` (required, a secret: masked like the database password and never logged), `INGEST_WATCH_DIR` (required, an existing folder) and `INGEST_POLL_SECONDS` (default 5, positive). Compose also reads `INGEST_WATCH_DIR` as the host folder it mounts at `/watch` for the `watcher` service.
- `VLLMSettings` names the local vLLM server, which runs from its own project and speaks the OpenAI API: `VLLM_BASE_URL` (default `http://127.0.0.1:8000/v1` for a backend on the host; Compose sets `http://vllm:8000/v1` and attaches the backend to vLLM's `llm` network), `VLLM_MODEL` (the server's served model name, its `MODEL_ALIAS`; default `chat`, which unset or empty also means; endpoints that need the model answer 503 `LLM_UNAVAILABLE` while vLLM is unreachable), `VLLM_API_KEY` (a secret, equal to the server's own `VLLM_API_KEY`; default `EMPTY` suits a server started without one), `VLLM_TIMEOUT_SECONDS` (default 30, the time allowed to wait for the answer per attempt; each retry gets its own), `VLLM_CONNECT_TIMEOUT_SECONDS` (default 2, so an unreachable server fails fast) and `VLLM_MAX_RETRIES` (default 2, retries of a connection error, timeout, 429 or 5xx before the call counts as failed). The server must run with `--enable-auto-tool-choice` and a `--tool-call-parser` for its model. Because the backend joins the `llm` network, `docker compose up` for Clarifin fails until the vLLM project has created that network. `GET /health/vllm` reports whether vLLM answers, accepts the key and serves the model; it is deliberately not the backend container's health check, so a stopped vLLM never restarts the backend.
- `LLMRoutingSettings` holds `LLM_INTENT_PROVIDER` (default `vllm`), which reads the report request, and `LLM_CONTEXT_PROVIDER` (default `gemini`), which writes the web context from the search results; those results can fill most of a small local model's context window. Both take the three values below, and any other is rejected at start-up, an empty one included: `vllm` answers from the local server only, `gemini` from Google only, and `auto` asks vLLM first and falls back to Gemini when vLLM is unreachable, times out or answers 5xx; any other failure, and a failure of the last provider, answers 503 `LLM_UNAVAILABLE`, except while writing web context, where the report is sent without it. `auto` without `GEMINI_API_KEY` behaves like `vllm`. Privacy: with `gemini` or a fallback under `auto`, what that call sends leaves the machine for Google: the request text and tool results when reading the request, the issuer's name and the pages found when writing web context. Timing: when vLLM accepts connections but never answers, Gemini takes over after about `(VLLM_MAX_RETRIES + 1) × VLLM_TIMEOUT_SECONDS` plus short backoff (about 90 s with the defaults); when the container is down it takes over after about 2 s. Nginx waits 180 s for `/api/v1/report` (`proxy_read_timeout`) and its default 60 s for every other route; past that the caller sees 504. Keep `(VLLM_MAX_RETRIES + 1) × VLLM_TIMEOUT_SECONDS`, plus Gemini's answer time under `auto`, plus the 45 s limit for web search and writing under it, or raise it. That covers one call that hangs: reading a request takes up to four model calls, each with its own allowance, so a vLLM that is slow on every one of them can still end in 504.
- `GeminiSettings` names Google Gemini's OpenAI-compatible endpoint, an optional second provider: `GEMINI_API_KEY` (a secret; unset means Gemini is not configured: the app warns at start-up, and a call that chooses it fails as `LLM_UNAVAILABLE`), `GEMINI_MODEL` (default `gemini-3.8-flash`; `config.env` sets the one in use. Web context must be written within the limit under [Web search](#web-search), so a model that is slow or often overloaded leaves reports without it), `GEMINI_BASE_URL` (default `https://generativelanguage.googleapis.com/v1beta/openai/`) and `GEMINI_TIMEOUT_SECONDS` (default 60). Compose passes `GEMINI_API_KEY` from `.env` and the model and timeout from `config.env` to the backend container; an unset or empty `GEMINI_MODEL` falls back to the default. Which provider answers which call is set in `LLMRoutingSettings`. `GET /health/vllm` does not check Gemini.
- `WebSearchSettings` names the Tavily search API: `TAVILY_API_KEY` (a secret, in `.env`; unset or empty means web search is not configured: the app warns at start-up, and reports say that web information is not available unless the issuer's results are still cached), `TAVILY_TIMEOUT_SECONDS` (default 20, per search) and `TAVILY_BASE_URL` (default `https://api.tavily.com`). Compose passes the key from `.env`. Only the issuer's name and the topic's search words are sent to Tavily, never the request text.

### Web search

A report searches the web once per topic (`profile` and `risks`). Each search costs Tavily credits, so its results are cached in Redis under `websearch:v1:<topic>:<TICKER>`: for 30 days, or 1 day when nothing was found, always until midnight in Jakarta. What the model writes from them is not cached, so every report makes one writing call. A failed search is not cached either. When Redis fails during a report, the search runs without the cache; while Redis is down no report can be requested at all, because the session cookie is checked there.

Search and writing together get 45 seconds (`GATHER_TIMEOUT_SECONDS` in `report/web_search/service.py`); past that the report is sent without web context. Results that arrived in time stay cached, so a second try is faster.

To search an issuer again before its results expire, for example after a change of name or a major event, delete its keys:

```powershell
docker compose exec redis redis-cli DEL websearch:v1:profile:<TICKER> websearch:v1:risks:<TICKER>
```

A change to a query or a search parameter raises the version in the key (`CACHE_KEY` in the same file), so every issuer is searched again on its next report and the old keys expire on their own. A change to the writing style (`report/web_search/SKILL.md`) or to the model needs no new version; under Compose it takes effect after the backend is rebuilt or recreated.

### Upload limits

`UploadSettings` holds these ceilings, all positive integers loaded at startup:

| Environment variable | Default |
|---|---|
| `UPLOAD_MAX_BYTES` | 26,214,400 bytes (25 MiB compressed ZIP) |
| `UPLOAD_MAX_UNCOMPRESSED_BYTES` | 209,715,200 bytes (200 MiB total extracted) |
| `UPLOAD_MAX_FILE_BYTES` | 26,214,400 bytes (25 MiB per extracted file) |
| `UPLOAD_MAX_FILES` | 200 archive entries, including directories |

The whole request is capped at `UPLOAD_MAX_BYTES + 65,536` bytes for multipart overhead. This caps storage per request; deployments should independently configure request timeouts and concurrent-request limits.

## Verification

```powershell
uv run --env-file .env pytest --basetemp=.pytest_cache/filings-tests
uv run mypy src
uv run ruff check src tests
uv run ruff format --check src tests
```

Integration tests use session-local temporary tables created from `db/schema.sql` in the real PostgreSQL container. Application tables and existing filings remain untouched. Temporary tables disappear when the test connection closes.
