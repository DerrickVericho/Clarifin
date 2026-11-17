"""API key storage, authentication, authorization and CLI against real PostgreSQL."""

import asyncio
import json
import logging
from typing import Annotated

import asyncpg
import pytest
from fastapi import Depends, FastAPI

from auth import cli
from auth.dependencies import require_role
from auth.errors import (
    ApiKeyNameTakenException,
    ApiKeyNotFoundException,
    AuthUnavailableException,
    InvalidApiKeyNameException,
    UnauthenticatedException,
)
from auth.records import AccessRole, Principal
from auth.services import API_KEY_PREFIX, ApiKeyService, hash_secret
from shared.config.db import create_database_engine
from shared.config.settings import (
    AuthSettings,
    DatabaseSettings,
    RedisSettings,
    UploadSettings,
)
from shared.exceptions.exception_handlers import configure_exception_handlers
from shared.resources import AppResources, create_redis_client
from tests.extraction.test_ingest import (
    TEST_API_KEY,
    HTTPResult,
    application,
    database,
    raw_connection,
    request,
    sessions,
    upload,
)

API_KEY = b"x-api-key"


def test_table_rejects_bad_role_raw_secret_and_duplicates() -> None:
    async def scenario() -> None:
        async with database() as pool, raw_connection(pool) as connection:
            insert = "INSERT INTO api_key (name, key_sha256, role) VALUES ($1, $2, $3)"
            digest = hash_secret("another-secret")

            with pytest.raises(asyncpg.CheckViolationError, match="api_key_role_check"):
                await connection.execute(insert, "agent", digest, "owner")
            with pytest.raises(
                asyncpg.CheckViolationError, match="api_key_key_sha256_check"
            ):
                await connection.execute(insert, "agent", "x" * 64, "admin")
            with pytest.raises(asyncpg.UniqueViolationError, match="api_key_name_key"):
                await connection.execute(insert, "test-uploader", digest, "admin")
            with pytest.raises(
                asyncpg.UniqueViolationError, match="api_key_key_sha256_key"
            ):
                await connection.execute(
                    insert, "agent", hash_secret(TEST_API_KEY), "admin"
                )

            await connection.execute(insert, "reader", digest, "user")

    asyncio.run(scenario())


def test_issued_key_authenticates_until_revoked() -> None:
    async def scenario() -> None:
        async with database() as pool:
            service = ApiKeyService(sessions(pool))
            secret = await service.issue_key("agent-upload", AccessRole.UPLOADER)
            assert secret.startswith(API_KEY_PREFIX)
            assert len(secret) == len(API_KEY_PREFIX) + 43

            principal = await service.authenticate(secret)
            assert principal == Principal("agent-upload", AccessRole.UPLOADER)

            async with raw_connection(pool) as connection:
                stored = await connection.fetchval(
                    "SELECT key_sha256 FROM api_key WHERE name = 'agent-upload'"
                )
            assert stored == hash_secret(secret)
            assert secret not in stored

            await service.revoke_key("agent-upload")
            with pytest.raises(UnauthenticatedException):
                await service.authenticate(secret)

            listed = {key.name: key for key in await service.list_keys()}
            assert listed["agent-upload"].revoked_at is not None
            assert listed["test-uploader"].revoked_at is None

    asyncio.run(scenario())


def test_key_management_rejects_blank_taken_and_unknown_names() -> None:
    async def scenario() -> None:
        async with database() as pool:
            service = ApiKeyService(sessions(pool))

            with pytest.raises(InvalidApiKeyNameException):
                await service.issue_key("  ", AccessRole.ADMIN)
            with pytest.raises(ApiKeyNameTakenException):
                await service.issue_key("test-uploader", AccessRole.ADMIN)
            with pytest.raises(ApiKeyNotFoundException):
                await service.revoke_key("nobody")
            with pytest.raises(UnauthenticatedException):
                await service.authenticate("not-a-key")

    asyncio.run(scenario())


def test_unreachable_database_makes_authentication_unavailable() -> None:
    async def scenario() -> None:
        refused = await create_database_engine(
            DatabaseSettings(
                database_url="postgresql://clarifin:secret@127.0.0.1:1/clarifin",
                db_pool_min_size=0,
            )
        )
        try:
            with pytest.raises(AuthUnavailableException):
                await ApiKeyService(sessions(refused)).authenticate(TEST_API_KEY)
        finally:
            await refused.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param((), id="missing"),
        pytest.param(((API_KEY, b"wrong"),), id="unknown"),
        pytest.param(((b"authorization", b"Bearer anything"),), id="bearer"),
        pytest.param(
            (
                (API_KEY, TEST_API_KEY.encode()),
                (b"authorization", b"Bearer anything"),
            ),
            id="both",
        ),
    ],
)
def test_upload_rejects_unusable_credentials(
    headers: tuple[tuple[bytes, bytes], ...],
) -> None:
    async def scenario() -> HTTPResult:
        async with database() as pool:
            return await upload(application(pool), b"unread package", headers=headers)

    result = asyncio.run(scenario())

    assert result.status == 401
    assert json.loads(result.body)["error"]["code"] == "UNAUTHENTICATED"
    assert (b"www-authenticate", b'APIKey header="X-API-Key"') in result.headers


def test_revoked_key_cannot_upload_and_health_needs_no_key() -> None:
    async def scenario() -> tuple[HTTPResult, HTTPResult]:
        async with database() as pool:
            app = application(pool)
            await ApiKeyService(sessions(pool)).revoke_key("test-uploader")

            rejected = await upload(app, b"unread package")
            health = await request(
                app,
                b"",
                content_type="text/plain",
                method="GET",
                path="/health",
                headers=(),
            )
            return rejected, health

    rejected, health = asyncio.run(scenario())

    assert rejected.status == 401
    assert health.status == 200


def test_role_check_admits_allowed_roles_and_logs_the_caller(
    caplog: pytest.LogCaptureFixture,
) -> None:
    probe = FastAPI()
    configure_exception_handlers(probe)

    @probe.get("/admin-only")
    async def admin_only(
        caller: Annotated[Principal, Depends(require_role(AccessRole.ADMIN))],
    ) -> str:
        """Echo the admitted caller."""
        return caller.name

    async def scenario() -> tuple[HTTPResult, HTTPResult]:
        async with database() as pool:
            probe.state.resources = AppResources(
                pool,
                sessions(pool),
                UploadSettings(),
                create_redis_client(RedisSettings()),
                AuthSettings(),
            )
            admin = await ApiKeyService(sessions(pool)).issue_key(
                "operator", AccessRole.ADMIN
            )

            async def call(secret: str) -> HTTPResult:
                """Request the admin-only route with one API key."""
                return await request(
                    probe,
                    b"",
                    content_type="text/plain",
                    method="GET",
                    path="/admin-only",
                    headers=((API_KEY, secret.encode()),),
                )

            return await call(TEST_API_KEY), await call(admin)

    with caplog.at_level(logging.INFO, logger="auth.dependencies"):
        uploader, admin = asyncio.run(scenario())

    assert uploader.status == 403
    assert json.loads(uploader.body)["error"]["code"] == "FORBIDDEN"
    assert admin.status == 200
    assert json.loads(admin.body) == "operator"

    callers = [
        (record.__dict__["principal"], record.__dict__["role"])
        for record in caplog.records
        if record.msg == "request_authenticated"
    ]
    assert callers == [("test-uploader", "uploader"), ("operator", "admin")]
    assert all(TEST_API_KEY not in record.getMessage() for record in caplog.records)


def test_user_role_may_not_upload() -> None:
    async def scenario() -> HTTPResult:
        async with database() as pool:
            reader = await ApiKeyService(sessions(pool)).issue_key(
                "reader", AccessRole.USER
            )
            return await upload(
                application(pool),
                b"unread package",
                headers=((API_KEY, reader.encode()),),
            )

    result = asyncio.run(scenario())

    assert result.status == 403
    assert json.loads(result.body)["error"]["code"] == "FORBIDDEN"


def test_cli_creates_lists_and_revokes_keys() -> None:
    async def scenario() -> list[str]:
        async with database() as pool:
            factory = sessions(pool)
            redis = create_redis_client(RedisSettings())

            async def command(*argv: str) -> str:
                """Run one CLI command against the isolated database."""
                return await cli.execute(
                    cli.build_parser().parse_args(argv), factory, redis
                )

            created = await command("create", "agent-upload", "--role", "uploader")
            secret = created.rsplit(" ", 1)[-1]
            principal = await ApiKeyService(factory).authenticate(secret)
            assert principal == Principal("agent-upload", AccessRole.UPLOADER)

            return [
                created,
                await command("revoke", "agent-upload"),
                await command("list"),
            ]

    created, revoked, listed = asyncio.run(scenario())

    assert created.startswith("Created agent-upload (uploader).")
    assert revoked == "Revoked agent-upload."
    assert "agent-upload\tuploader\t" in listed
    assert "revoked " in listed
    assert "test-uploader\tuploader\t" in listed


def test_cli_reports_application_errors_with_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def missing(*_: object) -> str:
        """Fail the way revoking an unknown key does."""
        raise ApiKeyNotFoundException()

    monkeypatch.setattr(cli, "run", missing)

    assert cli.main(["revoke", "nobody"]) == 1
    assert capsys.readouterr().err == "error: No active API key has this name\n"
