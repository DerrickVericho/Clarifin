"""Constraints on the Google sign-in allowlist and login history, against real PostgreSQL."""

import asyncio
import re
from datetime import timedelta

import asyncpg
import pytest

from auth.records import AccessRole
from auth.services import hash_secret
from shared.models.api_key import ROLE_CHECK
from tests.extraction.test_ingest import database, raw_connection

INSERT_USER = "INSERT INTO app_user (email, google_sub, role) VALUES ($1, $2, $3)"
INSERT_SESSION = (
    "INSERT INTO user_session (user_id, token_sha256, expires_at) "
    "VALUES ($1, $2, now() + $3::interval)"
)


def test_role_check_lists_exactly_the_access_roles() -> None:
    # shared.models cannot import auth, so this test is what keeps the two lists equal.
    assert set(re.findall(r"'(\w+)'", ROLE_CHECK)) == {
        role.value for role in AccessRole
    }


def test_app_user_rejects_bad_role_uppercase_email_and_duplicates() -> None:
    async def scenario() -> None:
        async with database() as pool, raw_connection(pool) as connection:
            await connection.execute(INSERT_USER, "owner@example.com", "sub-1", "admin")

            with pytest.raises(
                asyncpg.CheckViolationError, match="app_user_role_check"
            ):
                await connection.execute(INSERT_USER, "a@example.com", None, "owner")
            with pytest.raises(
                asyncpg.CheckViolationError, match="app_user_email_check"
            ):
                await connection.execute(INSERT_USER, "A@Example.com", None, "admin")
            with pytest.raises(
                asyncpg.UniqueViolationError, match="app_user_email_key"
            ):
                await connection.execute(
                    INSERT_USER, "owner@example.com", None, "admin"
                )
            with pytest.raises(
                asyncpg.UniqueViolationError, match="app_user_google_sub_key"
            ):
                await connection.execute(INSERT_USER, "b@example.com", "sub-1", "admin")

            # Many users may still be waiting for their first login.
            await connection.execute(INSERT_USER, "c@example.com", None, "uploader")
            await connection.execute(INSERT_USER, "d@example.com", None, "user")

    asyncio.run(scenario())


def test_user_session_rejects_raw_token_bad_expiry_unknown_user_and_duplicates() -> (
    None
):
    async def scenario() -> None:
        async with database() as pool, raw_connection(pool) as connection:
            user_id = await connection.fetchval(
                "INSERT INTO app_user (email, role) VALUES ($1, $2) RETURNING id",
                "owner@example.com",
                "uploader",
            )
            digest = hash_secret("cookie-token")
            await connection.execute(INSERT_SESSION, user_id, digest, timedelta(days=7))

            with pytest.raises(
                asyncpg.CheckViolationError, match="user_session_token_sha256_check"
            ):
                await connection.execute(
                    INSERT_SESSION, user_id, "x" * 64, timedelta(days=7)
                )
            with pytest.raises(
                asyncpg.CheckViolationError, match="user_session_expires_at_check"
            ):
                await connection.execute(
                    INSERT_SESSION, user_id, hash_secret("other"), timedelta(0)
                )
            with pytest.raises(
                asyncpg.ForeignKeyViolationError, match="user_session_user_id_fkey"
            ):
                await connection.execute(
                    INSERT_SESSION, user_id + 1, hash_secret("other"), timedelta(days=7)
                )
            with pytest.raises(
                asyncpg.UniqueViolationError, match="user_session_token_sha256_key"
            ):
                await connection.execute(
                    INSERT_SESSION, user_id, digest, timedelta(days=7)
                )

    asyncio.run(scenario())
