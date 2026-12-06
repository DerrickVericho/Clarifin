# Authentication

How the backend decides who a request comes from and what that caller may do, and the rules a feature follows when it protects an endpoint. This is the internal design; the caller-facing contract, terminal administration and table columns are documented separately.

## 1. Principles

1. **One credential per request.** A request carries either an API key (machines: agents, scripts, the folder watcher) or a session cookie (people in the browser). Both together, or a bearer token, count as no credential.
2. **The server never stores a secret.** API keys and session tokens are random, shown once, and stored only as their SHA-256. A lost secret is replaced, never recovered.
3. **Authorization is by role.** Every caller holds exactly one role: `admin`, `uploader` or `user`. There are no per-resource permissions yet.
4. **A refusal never says which check failed.** Unknown, revoked and ambiguous credentials all answer the same 401; a refused sign-in always lands on the same failure page.
5. **Google is the only identity provider, and only for identity.** The scope is `openid email profile`: no Google API access, no refresh token, and Google's own tokens are discarded after sign-in.
6. **Administration stays in the terminal.** No HTTP endpoint creates, revokes or changes keys and users.

## 2. Components

| Component | Does | Never |
|---|---|---|
| `require_role(*roles)` | The one dependency a feature puts on a protected endpoint; admits callers whose role is listed, else 403 | Read credentials itself |
| `get_current_principal` | Applies the one-credential rule, resolves the API key or cookie to a `Principal`, logs `request_authenticated` | Check roles |
| `get_session_principal`, `require_session_token` | Accept the session cookie only, for the browser's own endpoints (`/me`, logout); apply the CSRF guard to writes | Accept an API key |
| CSRF guard | Admits a cookie-authenticated write only with `X-Clarifin-CSRF: 1` from the app's own origin | Apply to API-key requests |
| `ApiKeyService` | Issue, authenticate, revoke and list keys | Return a stored secret |
| `UserService` | Register, disable and re-role users; turn a Google identity into a user, signing it up on first login | Touch Google directly |
| `SessionService` | Start, check and end browser sessions | Read the database on `check` |
| Google adapter (`login_redirect`, `verify_callback`) | The only code that imports Authlib; turns Google's callback into a `GoogleIdentity` | Decide whether the person may sign in |
| Repositories | SQL for `api_key`, `app_user` and `user_session` | Business rules |
| Terminal commands | Key and user administration through the services | Serve HTTP |

Records: `AccessRole` (the three roles), `Principal` (the caller of one request, named by key name or email, never by secret), `GoogleIdentity` (the verified claims sign-in decides on) and `ActiveSession` (what Redis holds for a live session).

## 3. A protected request

1. If the application has no resources (outside its lifespan), answer 503.
2. Count credentials: a bearer header, or both or neither of key and cookie, answers 401.
3. **API key:** look up the SHA-256 of the whole header value among active keys in PostgreSQL. Not found or revoked answers 401. Keys are read from the database on every request, so a revocation takes effect at once.
4. **Session cookie:** for any method other than `GET` and `HEAD`, run the CSRF guard first (403 on failure). Then one Redis `GET` of `session:<token_sha256>`; a missing key answers 401. The database is not read.
5. Log `request_authenticated` with the principal's name and role.
6. `require_role` compares the role with the endpoint's list: 403 when it is not there.

A database or Redis outage at any step answers 503, not 500: the auth services wrap every database and Redis call and translate an unreachable store into `AuthUnavailableException`.

The CSRF guard accepts a write when `X-Clarifin-CSRF: 1` is present and `Sec-Fetch-Site` is `same-origin`. A browser without Fetch Metadata must send an `Origin` equal to the app's origin, which is the scheme and host of `GOOGLE_REDIRECT_URI`; with that unset nothing matches, so a missing `Origin` can never equal a missing setting.

## 4. API keys

- A key is `clf_` followed by 32 random bytes in URL-safe base64. The prefix marks a leaked key as Clarifin's to a reader or a secret scanner; keys issued before the prefix still authenticate because lookup is by the digest of the whole string.
- A key's name is unique among all keys, active or revoked, so a name in a log always means one key.
- A key holds any of the three roles, chosen when it is issued; it cannot be changed, only revoked and replaced.
- Revoking stamps `revoked_at`; the row stays as history.

## 5. Google sign-in and sessions

**Login.** The login route stores the `next` path in the signed state cookie and redirects to Google with `state`, `nonce` and PKCE (`S256`). `next` is kept only when it starts with a single `/`, contains no `\` and no control character, and is at most 512 characters; anything else becomes `/`. Without `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REDIRECT_URI` the route answers 503.

**Callback.** Authlib checks the state, exchanges the code and verifies the ID token. The ID token must carry an email. The profile picture is kept only when it is an HTTPS URL, because the browser loads it as an image. Then the identity is resolved:

1. The email must be verified.
2. A user already linked to this Google `sub` is that user. A Google email can change hands; the `sub` never does, so later logins always match on `sub`.
3. Otherwise a user registered ahead of time with this email and no `sub` is linked to it and keeps the role it was registered with. A registered email already linked to a different `sub` is refused.
4. Otherwise the person is signed up as `user`.
5. A disabled user is refused.

Two first logins of one new account racing each other leave one winner; the other is refused and can sign in again.

**Session.** A successful sign-in creates a random 32-byte token. The Redis key `session:<token_sha256>`, which holds the user ID, email, role and picture and expires after `SESSION_TTL_HOURS`, is set inside the transaction that writes the `user_session` history row, so a Redis failure rolls the row back. The browser receives the token in the `clarifin_session` cookie and is redirected to the saved `next` path. The session is never renewed: when it expires, the person signs in again.

**Ending a session.** Logout deletes the Redis key and stamps `revoked_at` on the history row; ending twice is harmless. Disabling a user or changing their role ends all their active sessions in the same transaction, because a live session holds the old role. The Redis keys are deleted before the transaction commits, so a Redis failure never leaves a session that is marked revoked but still authenticates.

## 6. Failures

All classes follow the rules in [ERRORS.md](ERRORS.md).

| Situation | Class | Code | Status |
|---|---|---|---|
| No credential, two credentials, a bearer token, an unknown or revoked key, an expired or ended session | `UnauthenticatedException` | `UNAUTHENTICATED` | 401, with `WWW-Authenticate` |
| The caller's role is not allowed | `ForbiddenException` | `FORBIDDEN` | 403 |
| A cookie-authenticated write fails the CSRF guard | `CsrfRejectedException` | `CSRF_REJECTED` | 403 |
| Database or Redis unreachable, no resources, Google sign-in not configured | `AuthUnavailableException` | `SERVICE_UNAVAILABLE` | 503 |
| Sign-in refused | `LoginRejectedException` | `LOGIN_REJECTED` | 401 class status; the callback answers 302 to `/?login=failed` |
| Terminal: blank key name, name taken, no such active key | `InvalidApiKeyNameException`, `ApiKeyNameTakenException`, `ApiKeyNotFoundException` | `INVALID_API_KEY_NAME`, `API_KEY_NAME_TAKEN`, `API_KEY_NOT_FOUND` | 400, 409, 404 |
| Terminal: invalid email, email taken, no such user | `InvalidEmailException`, `UserEmailTakenException`, `UserNotFoundException` | `INVALID_EMAIL`, `USER_EMAIL_TAKEN`, `USER_NOT_FOUND` | 400, 409, 404 |

A sign-in refusal carries a machine-readable `reason` for the `login_rejected` log only: `google_error` (denied consent, stale state, bad token or no email), `email_unverified`, `sub_mismatch`, `disabled` or `signup_conflict`. The browser never sees it. Terminal commands print the error's message and exit with code 1.

## 7. Rules for code

1. **Protect an endpoint only with `require_role`,** listing every allowed role explicitly. Never read `X-API-Key`, the cookie or `Authorization` in a feature.
2. **A feature imports from auth only `require_role` and its records** (`AccessRole`, `Principal`). Services, repositories and the Google adapter stay inside auth.
3. **Never log or return a secret or its digest.** Logs name the caller by key name or email, with its role.
4. **Generate secrets with `secrets`** and store them only through `hash_secret`. Compare by looking up the digest, never by comparing raw strings.
5. **Anything that changes what a person may do ends their active sessions** in the same transaction.
6. **Adding or renaming a role** changes `AccessRole`, the database `CHECK` constraints (a migration) and the role table in the API document: ask before doing it.
7. **Only the Google adapter imports Authlib.** Tests replace that one step through the `google_verifier` dependency, never by mocking Authlib.
8. **Wrap every new database or Redis call in auth with the outage translation,** so an outage answers 503 instead of 500.

## 8. Tests

Auth tests run against the real PostgreSQL and Redis containers; only Google is replaced, through the `google_verifier` dependency. A new protected endpoint is tested at least for: no credential (401), a role that is not allowed (403), each allowed role (passes), and, when it accepts the cookie and is not `GET` or `HEAD`, a write without the CSRF header (403).
