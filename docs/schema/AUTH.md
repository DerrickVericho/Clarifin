# Auth

Column-level detail for the auth scope (`api_key`, `app_user`, `user_session`): type, nullability, meaning, an example row, and the traps. Relations to other scopes are in [SCHEMA.md](SCHEMA.md). How a key is sent and checked is in [API.md](../API.md#authentication).

Types follow `src/shared/models/api_key.py` and `src/shared/models/user.py`. If this file and the migrations disagree, the migrations win.

`app_user` and `user_session` (migration 0004) exist for Google sign-in. Until that code ships, no endpoint reads or writes them.

---

## 1. `api_key`

One row per machine credential (an agent, a script, a person using curl). Human browser logins are not stored here.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `id` | `bigint` | no | PK, generated | surrogate key |
| `name` | `text` | no | `UNIQUE` | who holds the key; logged instead of the key |
| `key_sha256` | `char(64)` | no | `UNIQUE`; `~ '^[0-9a-f]{64}$'` | lowercase hex SHA-256 of the secret |
| `role` | `text` | no | `IN ('admin', 'uploader', 'user')` | what the key may do |
| `created_at` | `timestamptz` | no | `now()` | issue time |
| `revoked_at` | `timestamptz` | yes | | NULL while active; set once when revoked |

```
name          agent-upload
key_sha256    3f1c…e9a0  (64 hex characters)
role          uploader
created_at    2026-11-11 20:30:00+07
revoked_at    NULL
```

**Traps**

- **The secret is never stored.** Only `python -m auth.cli create` sees it, and prints it once. A lost secret cannot be recovered: revoke the key and issue a new one.
- **SHA-256, not a slow password hash.** The secret is `clf_` plus 32 random bytes from `secrets.token_urlsafe`, so it cannot be guessed; a slow hash would only cost a lookup on every request. Never store a human-chosen password in this table.
- **The digest covers the prefix.** `key_sha256` hashes the whole string, `clf_` included. Keys issued before the prefix existed have none and still authenticate; nothing in this table tells the two apart.
- **The hex `CHECK` guards against storing a raw secret.** A secret is 47 characters (43 without the prefix) and not hex, so it fails the pattern.
- **Revoking never deletes.** The row keeps its `name`, so a revoked name cannot be reused; issue the replacement under a new name.
- **No key is ever seeded by a migration.** Migrations run in every environment, so a seeded key would be a known credential in production. Tests insert their own keys into temporary tables.
- **`user`, `uploader`, `admin`.** The upload endpoint admits `uploader` and `admin`; `user` is refused with 403. Future administrative endpoints admit only `admin`, so an agent should hold `uploader`. Migration 0004 added `user` to this `CHECK`; downgrading it fails while a key holds `user`.

---

## 2. `app_user`

One row per person who signs in with Google. The first login of a new verified email creates the row with role `user`; the terminal can also add a row with any role beforehand, and raises roles later.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `id` | `bigint` | no | PK, generated | surrogate key |
| `email` | `text` | no | `UNIQUE`; `email = lower(email)` | address a pre-registered row is matched on at the first login |
| `google_sub` | `text` | yes | `UNIQUE` | Google's stable account id; NULL until the first login stores it |
| `role` | `text` | no | `IN ('admin', 'uploader', 'user')` | what the person may do |
| `created_at` | `timestamptz` | no | `now()` | when the person was added |
| `disabled_at` | `timestamptz` | yes | | NULL while the person may sign in |

```
email         owner@example.com
google_sub    109876543210987654321
role          uploader
created_at    2026-11-14 21:00:00+07
disabled_at   NULL
```

**Traps**

- **Match on `google_sub` after the first login, never on email alone.** A Google address can change hands or be renamed; `sub` cannot.
- **Lowercase before insert.** The `CHECK` refuses `Owner@Example.com` instead of silently storing a second spelling.
- **Disabling never deletes.** `user_session` rows point here, and the history must survive.

---

## 3. `user_session`

One row per browser login, kept as history. Whether a session is still usable is answered by Redis (`session:<token_sha256>`, TTL until `expires_at`), not by this table.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `id` | `bigint` | no | PK, generated | surrogate key |
| `user_id` | `bigint` | no | FK `app_user(id)`, `RESTRICT` | who logged in |
| `token_sha256` | `char(64)` | no | `UNIQUE`; `~ '^[0-9a-f]{64}$'` | lowercase hex SHA-256 of the cookie token |
| `created_at` | `timestamptz` | no | `now()` | login time |
| `expires_at` | `timestamptz` | no | `expires_at > created_at` | absolute end of the session |
| `revoked_at` | `timestamptz` | yes | | set on logout or when the user is disabled |
| `client_ip` | `inet` | yes | | address from the request context |
| `user_agent` | `text` | yes | | `User-Agent` header as sent |

```
user_id       1
token_sha256  8b2e…41c7  (64 hex characters)
created_at    2026-11-14 21:05:00+07
expires_at    2026-11-21 21:05:00+07
revoked_at    NULL
client_ip     172.18.0.1
user_agent    Mozilla/5.0 …
```

**Traps**

- **The cookie token is never stored**, only its SHA-256, exactly as for `api_key`. A database leak yields no usable session.
- **Revoking updates both places.** `revoked_at` is set and the Redis key deleted in one database transaction that commits only after Redis succeeds, so a Redis failure never leaves a session marked revoked while it still authenticates. A row with `revoked_at` NULL whose Redis key is gone simply expired.
- **No index on `user_id` yet.** Only disabling a user reads by it; add one if the table grows large.
