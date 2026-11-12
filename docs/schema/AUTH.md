# Auth

Column-level detail for the auth scope (`api_key`): type, nullability, meaning, an example row, and the traps. Relations to other scopes are in [SCHEMA.md](SCHEMA.md). How a key is sent and checked is in [API.md](../API.md#authentication).

Types follow `src/shared/models/api_key.py`. If this file and the migrations disagree, the migrations win.

---

## 1. `api_key`

One row per machine credential (an agent, a script, a person using curl). Human browser logins are not stored here.

| column | type | null | constraint / default | meaning |
|---|---|---|---|---|
| `id` | `bigint` | no | PK, generated | surrogate key |
| `name` | `text` | no | `UNIQUE` | who holds the key; logged instead of the key |
| `key_sha256` | `char(64)` | no | `UNIQUE`; `~ '^[0-9a-f]{64}$'` | lowercase hex SHA-256 of the secret |
| `role` | `text` | no | `IN ('admin', 'uploader')` | what the key may do |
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
- **SHA-256, not a slow password hash.** The secret is 32 random bytes from `secrets.token_urlsafe`, so it cannot be guessed; a slow hash would only cost a lookup on every request. Never store a human-chosen password in this table.
- **The hex `CHECK` guards against storing a raw secret.** A secret is 43 URL-safe characters, so it fails the pattern.
- **Revoking never deletes.** The row keeps its `name`, so a revoked name cannot be reused; issue the replacement under a new name.
- **No key is ever seeded by a migration.** Migrations run in every environment, so a seeded key would be a known credential in production. Tests insert their own keys into temporary tables.
- **`uploader` vs `admin`.** The upload endpoint admits both. Future administrative endpoints admit only `admin`, so an agent should hold `uploader`.
