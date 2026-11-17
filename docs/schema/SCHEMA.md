# Schema

Every table, grouped by scope, and how the tables relate. Column-level detail lives in one file per scope; read only the scope you need.

Mappings: `src/shared/models/`. Applied by: `db/migrations/`. Generated DDL: `db/schema.sql`.

---

## 1. Scopes

| scope | tables | detail |
|---|---|---|
| filings | `filing`, `role`, `fact`, `disclosure` | [FILINGS.md](FILINGS.md) |
| auth | `api_key`, `app_user`, `user_session` | [AUTH.md](AUTH.md) |

A new scope gets its own file here and a row in this table.

---

## 2. Relations

```
filing  ──►  role  ──┬──►  fact
                     │
                     └──►  disclosure

app_user  ──►  user_session
```

| table | one row per | key | references | on delete |
|---|---|---|---|---|
| `filing` | uploaded package | `id`; unique `source_sha256` | — | — |
| `role` | role file in the package | `(filing_id, role_code)` | `filing(id)` | cascade |
| `fact` | reported number | `id` | `role(filing_id, role_code)` | cascade |
| `disclosure` | prose text or member name | `id` | `role(filing_id, role_code)` | cascade |
| `api_key` | machine credential | `id`; unique `name`, unique `key_sha256` | — | — |
| `app_user` | person allowed to sign in with Google | `id`; unique `email`, unique `google_sub` | — | — |
| `user_session` | browser login | `id`; unique `token_sha256` | `app_user(id)` | restrict |

`api_key` stands alone: no table references it and it references none. Users are disabled, never deleted, so `user_session` keeps the default `RESTRICT`.

---

## 3. Changing the schema

One direction, so the three copies cannot drift:

```
models (src/shared/models)  ──►  migration (db/migrations/versions)  ──►  db/schema.sql
```

1. Change the mapping in `src/shared/models/`. Name every CHECK constraint and index explicitly; `Base.metadata` names primary keys, unique keys and foreign keys the way PostgreSQL would.
2. `uv run alembic revision --autogenerate -m "<what changes>"` drafts the migration. Read and correct it: autogenerate reports a rename as drop plus add, which loses data, and does not compare CHECK expressions.
3. `uv run alembic upgrade head`, then `uv run alembic downgrade -1` and `upgrade head` again, against the local database.
4. From Git Bash: `uv run alembic upgrade head --sql > db/schema.sql`. It also creates and stamps `alembic_version`.
5. Update the scope file for any column change, and section 2 here for any new table or foreign key.
6. Commit model, migration, `db/schema.sql` and docs together. `tests/test_migrations.py` fails when `db/schema.sql` is stale or the migrated database differs from the models.

The backend container runs `alembic upgrade head` before serving. A database created before Alembic is adopted with `alembic stamp 0001` then `alembic upgrade head`; it keeps its rows.

Prefer additive migrations: a new table or a nullable column. Rename or drop across two releases (add and copy, move the code, then drop), and take a `pg_dump` before migrating a database whose rows matter.
