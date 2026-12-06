"""API and repository integration against the real PostgreSQL container."""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import socket
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from threading import Event
from typing import BinaryIO, cast
from zipfile import ZIP_DEFLATED, ZipFile

import asyncpg
import pytest
from fastapi import FastAPI
from opentelemetry.sdk.metrics import MeterProvider
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.types import Message, Scope

from auth.services import hash_secret
from extraction.parser.extract import extract_package
from extraction.parser.models import ExtractedPackage
from extraction.repositories import FilingRepository
from extraction.schemas import IngestResult
from extraction.services import ExtractionService
from extraction.validation import validate_and_extract as real_validate_and_extract
from main import create_app
from shared.config.db import create_database_engine
from shared.config.settings import (
    AuthSettings,
    DatabaseSettings,
    RedisSettings,
    Settings,
    UploadSettings,
)
from shared.models.financial_report import Filing as StoredFilingRecord
from shared.resources import AppResources, create_redis_client

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_ARCHIVE = ROOT / "data-test/BBCAXBRL.zip"

# Lives only in each test's temporary api_key table; never a real credential.
TEST_API_KEY = "test-uploader-secret"


@asynccontextmanager
async def database() -> AsyncIterator[AsyncEngine]:
    """Provide session-local tables in real Postgres without touching application data.

    Yields:
        Engine with one connection and temporary copies of the authoritative tables.
    """
    engine = await create_database_engine(
        DatabaseSettings(db_pool_min_size=0, db_pool_max_size=1)
    )
    try:
        try:
            async with raw_connection(engine) as connection:
                # Temporary tables shadow public tables and vanish when this session closes.
                await connection.execute(
                    (ROOT / "db/schema.sql")
                    .read_text()
                    .replace("CREATE TABLE", "CREATE TEMP TABLE")
                )
                await connection.execute(
                    "INSERT INTO api_key (name, key_sha256, role) "
                    "VALUES ('test-uploader', $1, 'uploader')",
                    hash_secret(TEST_API_KEY),
                )
        except OSError as exc:
            pytest.fail(
                f"PostgreSQL is unreachable ({exc}); start it with `docker compose up -d db`",
                pytrace=False,
            )
        yield engine
    finally:
        await engine.dispose()


@asynccontextmanager
async def raw_connection(engine: AsyncEngine) -> AsyncIterator[asyncpg.Connection]:
    """Expose the pooled asyncpg connection for direct database assertions."""
    async with engine.connect() as connection:
        pooled = await connection.get_raw_connection()
        yield cast(asyncpg.Connection, pooled.driver_connection)


def package_zip(*, revision: int = 0, wrapper: bool = False) -> bytes:
    """Build a sample upload with an optional revised value or wrapper."""
    if not revision and not wrapper:
        return SAMPLE_ARCHIVE.read_bytes()

    stream = BytesIO()
    with (
        ZipFile(SAMPLE_ARCHIVE) as source,
        ZipFile(stream, "w", ZIP_DEFLATED) as archive,
    ):
        for name in sorted(source.namelist()):
            content = source.read(name)
            if revision and name == "4322000.html":
                if b"49,765,390" not in content:
                    raise ValueError("Sample revision marker is missing")
                content = content.replace(
                    b"49,765,390", f"49,765,39{revision}".encode(), 1
                )
            archive.writestr(("wrapper/" if wrapper else "") + name, content)

    return stream.getvalue()


@dataclass
class HTTPResult:
    """Captured ASGI HTTP result."""

    status: int
    body: bytes
    headers: list[tuple[bytes, bytes]] = field(default_factory=list)


async def request(
    app: FastAPI,
    body: bytes,
    *,
    content_type: str,
    method: str = "POST",
    path: str = "/v1/filings",
    query: bytes = b"",
    raise_server_exceptions: bool = True,
    headers: Sequence[tuple[bytes, bytes]] = ((b"x-api-key", TEST_API_KEY.encode()),),
) -> HTTPResult:
    """Send real ASGI messages through the application and collect its response.

    Args:
        app: FastAPI application under test.
        body: Request bytes sent in small chunks without Content-Length.
        content_type: HTTP body media type.
        method: HTTP method.
        path: Request path.
        query: Raw query string, without the leading `?`.
    Returns:
        HTTP response status and body.
    """
    position = 0
    status = 0
    output = bytearray()
    response_headers: list[tuple[bytes, bytes]] = []
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "root_path": "",
        "headers": [(b"content-type", content_type.encode()), *headers],
        "client": ("127.0.0.1", 1000),
        "server": ("localhost", 80),
    }

    async def receive() -> Message:
        """Provide the next chunk of the request body.

        Returns:
            ASGI HTTP request message.
        """
        nonlocal position
        chunk = body[position : position + 8192]
        position += len(chunk)
        return {
            "type": "http.request",
            "body": chunk,
            "more_body": position < len(body),
        }

    async def send(message: Message) -> None:
        """Capture a response message.

        Args:
            message: ASGI response event.
        """
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
            response_headers.extend(message.get("headers", []))
        elif message["type"] == "http.response.body":
            output.extend(message.get("body", b""))

    try:
        await app(scope, receive, send)
    except Exception:
        if raise_server_exceptions or status != 500:
            raise
    return HTTPResult(status, bytes(output), response_headers)


async def upload(
    app: FastAPI,
    archive: bytes,
    *,
    field: str = "file",
    headers: Sequence[tuple[bytes, bytes]] = ((b"x-api-key", TEST_API_KEY.encode()),),
) -> HTTPResult:
    """Send a ZIP under a multipart file field.

    Args:
        app: Application under test.
        archive: ZIP bytes.
        field: Form field name.
    Returns:
        Captured HTTP response.
    """
    body = (
        f'--boundary\r\nContent-Disposition: form-data; name="{field}"; filename="inlineXBRL.zip"\r\nContent-Type: application/zip\r\n\r\n'.encode()
        + archive
        + b"\r\n--boundary--\r\n"
    )
    return await request(
        app,
        body,
        content_type="multipart/form-data; boundary=boundary",
        headers=headers,
    )


def application(
    engine: AsyncEngine,
    limits: UploadSettings | None = None,
    meter_provider: MeterProvider | None = None,
    *,
    auth: AuthSettings | None = None,
    redis: RedisSettings | None = None,
) -> FastAPI:
    """Build the production application around the isolated test engine."""
    upload_limits = limits or UploadSettings()
    auth_settings = auth or AuthSettings()
    meters = meter_provider or MeterProvider()
    app = create_app(Settings(upload=upload_limits, auth=auth_settings), meters)
    # The client connects lazily, so tests that never use a session never reach Redis.
    app.state.resources = AppResources(
        engine,
        sessions(engine),
        upload_limits,
        create_redis_client(redis or RedisSettings()),
        auth_settings,
    )
    return app


def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to the isolated test engine."""
    return async_sessionmaker(engine, expire_on_commit=False)


def test_api_insert_duplicate_revision_and_concurrent_duplicate() -> None:
    async def scenario() -> None:
        async with database() as pool:
            app = application(pool)
            archive = package_zip()
            response = await upload(app, archive)
            assert response.status == 201, response.body
            first = IngestResult.model_validate_json(response.body)
            assert first.filing.ticker == "BBCA"
            assert first.stored.numeric_facts > 0
            assert first.stored.disclosures > 0
            assert first.stored.roles > 0
            duplicate = await upload(app, package_zip(wrapper=True))
            assert duplicate.status == 200
            assert (
                IngestResult.model_validate_json(duplicate.body).filing_id
                == first.filing_id
            )
            revision = await upload(app, package_zip(revision=1))
            assert revision.status == 201
            revised = IngestResult.model_validate_json(revision.body)
            assert revised.filing == first.filing
            assert revised.filing_id != first.filing_id
            both = await asyncio.gather(
                upload(app, package_zip(revision=2)),
                upload(app, package_zip(revision=2)),
            )
            assert sorted(item.status for item in both) == [200, 201]
            assert (
                len(
                    {
                        IngestResult.model_validate_json(item.body).filing_id
                        for item in both
                    }
                )
                == 1
            )
            async with raw_connection(pool) as connection:
                assert await connection.fetchval("SELECT count(*) FROM filing") == 3
                assert (
                    await connection.fetchval(
                        "SELECT count(*) FROM fact WHERE filing_id=$1", first.filing_id
                    )
                    == first.stored.numeric_facts
                )
                assert (
                    await connection.fetchval(
                        "SELECT count(*) FROM disclosure WHERE filing_id=$1",
                        first.filing_id,
                    )
                    == first.stored.disclosures
                )
                row = await connection.fetchrow(
                    "SELECT value, raw_text, raw_scale, raw_sign FROM fact WHERE filing_id=$1 AND concept='InterestIncome'",
                    first.filing_id,
                )
                assert row is not None
                assert row["value"] == Decimal(49765390000000)
                assert await connection.fetchval(
                    "SELECT value FROM fact WHERE filing_id=$1 AND concept='InterestIncome'",
                    revised.filing_id,
                ) == Decimal(49765391000000)
            async with sessions(pool)() as session:
                existing = await FilingRepository(sessions(pool)).find_filing(
                    session, first.source_sha256
                )
                assert existing is not None and existing.status == "duplicate"
                assert isinstance(existing.filing, StoredFilingRecord)
                assert existing.filing.id == first.filing_id
                assert existing.filing.source_sha256 == first.source_sha256

    asyncio.run(scenario())


@pytest.mark.parametrize("broken_table", ["role", "fact", "disclosure"])
def test_constraint_failure_rolls_back_all_four_tables(
    broken_table: str, sample_package: Path
) -> None:
    async def scenario() -> None:
        original = extract_package(sample_package)
        facts = list(original.facts)
        if broken_table == "role":
            facts = [replace(fact, statement="invalid") for fact in facts]
        elif broken_table == "fact":
            index = next(i for i, fact in enumerate(facts) if fact.numeric is not None)
            numeric = facts[index].numeric
            assert numeric is not None
            facts[index] = replace(
                facts[index], numeric=replace(numeric, value=numeric.value + 1)
            )
        else:
            index = next(i for i, fact in enumerate(facts) if fact.text is not None)
            facts[index] = replace(facts[index], text="invalid\x00text")
        broken = replace(original, facts=tuple(facts))
        async with database() as pool:
            with pytest.raises(DBAPIError):
                await ExtractionService(
                    sessions(pool), UploadSettings()
                ).persist_package(broken)
            async with raw_connection(pool) as connection:
                for table in ("filing", "role", "fact", "disclosure"):
                    assert (
                        await connection.fetchval(f"SELECT count(*) FROM {table}") == 0
                    )
            service = ExtractionService(sessions(pool), UploadSettings())
            result = await service.persist_package(original)
            assert result.status == "ingested"
            assert (await service.persist_package(original)).status == "duplicate"

    asyncio.run(scenario())


def test_api_exceptions_limits_warnings_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, sample_package: Path
) -> None:
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    async def scenario() -> None:
        async with database() as pool:
            app = application(pool)
            invalid = await upload(app, b"corrupt")
            assert invalid.status == 400
            assert json.loads(invalid.body)["error"]["code"] == "INVALID_ARCHIVE"
            missing = await upload(app, package_zip(), field="wrong")
            assert missing.status == 422
            multiple = await request(
                app,
                b'--boundary\r\nContent-Disposition: form-data; name="file"; filename="inlineXBRL.zip"\r\nContent-Type: application/zip\r\n\r\n'
                + package_zip()
                + b'\r\n--boundary\r\nContent-Disposition: form-data; name="extra"\r\n\r\nvalue\r\n--boundary--\r\n',
                content_type="multipart/form-data; boundary=boundary",
            )
            assert multiple.status == 400
            assert json.loads(multiple.body)["error"]["code"] == "INVALID_REQUEST"
            stream = BytesIO()
            with ZipFile(stream, "w") as archive:
                archive.writestr("1210000.html", "empty")
            result = await upload(app, stream.getvalue())
            assert result.status == 400
            assert json.loads(result.body)["error"] == {
                "status_code": 400,
                "code": "MISSING_DEI",
                "message": "Package does not contain 1000000.html",
            }
            invalid_filing = BytesIO()
            with ZipFile(invalid_filing, "w") as archive:
                archive.writestr(
                    "1000000.html",
                    (sample_package / "1000000.html").read_bytes(),
                )
                archive.writestr("7210000.html", "unsupported entry point")
            rejected = await upload(app, invalid_filing.getvalue())
            assert rejected.status == 422
            assert json.loads(rejected.body)["error"]["code"] == "INVALID_FILING"
            small = application(pool, UploadSettings(upload_max_bytes=10))
            limited_zip = await upload(small, package_zip())
            assert limited_zip.status == 413
            assert (
                json.loads(limited_zip.body)["error"]["code"] == "UPLOAD_LIMIT_EXCEEDED"
            )
            oversized_body = await request(
                small, b"x" * (65536 + 11), content_type="application/zip"
            )
            assert oversized_body.status == 413
            assert (
                json.loads(oversized_body.body)["error"]["code"]
                == "UPLOAD_LIMIT_EXCEEDED"
            )
            original = extract_package(sample_package)
            warning_package = replace(
                original, filing=replace(original.filing, warnings=("example warning",))
            )
            assert (
                await ExtractionService(
                    sessions(pool), UploadSettings()
                ).persist_package(warning_package)
            ).warnings == ("example warning",)
            assert (
                await ExtractionService(
                    sessions(pool), UploadSettings()
                ).ingest_package(BytesIO(package_zip()))
            ).warnings == ("example warning",)
            assert not list(tmp_path.glob("clarifin-ingest-*"))
        app.state.resources = None
        unavailable = await upload(app, package_zip())
        assert unavailable.status == 503
        assert json.loads(unavailable.body)["error"]["code"] == "SERVICE_UNAVAILABLE"
        assert b"password" not in unavailable.body
        # Authentication needs the database, so it answers before request errors.
        assert (await upload(app, package_zip(), field="wrong")).status == 503
        assert not list(tmp_path.glob("clarifin-ingest-*"))

    asyncio.run(scenario())


def test_api_database_constraint_exception_is_safe_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, sample_package: Path
) -> None:
    import tempfile

    from extraction import services

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    original = extract_package(sample_package)
    facts = list(original.facts)
    index = next(i for i, fact in enumerate(facts) if fact.numeric)
    number = facts[index].numeric
    assert number is not None
    facts[index] = replace(
        facts[index], numeric=replace(number, value=number.value + 1)
    )
    broken = replace(original, facts=tuple(facts))

    def broken_parser(package: Path) -> ExtractedPackage:
        """Reproduce an incorrect numeric value reaching the real DB check.

        Args:
            package: Ignored input for this deliberate parser fault.
        Returns:
            Package containing the corrupted value.
        """
        return broken

    monkeypatch.setattr(services, "extract_package", broken_parser)

    async def scenario() -> None:
        async with database() as pool:
            result = await upload(application(pool), package_zip())
            assert result.status == 500
            assert json.loads(result.body)["error"]["code"] == "INGEST_FAILED"
            assert b"CHECK" not in result.body
            async with raw_connection(pool) as connection:
                for table in ("filing", "role", "fact", "disclosure"):
                    assert (
                        await connection.fetchval(f"SELECT count(*) FROM {table}") == 0
                    )
        assert not list(tmp_path.glob("clarifin-ingest-*"))

    asyncio.run(scenario())


def test_cancelled_ingest_waits_for_worker_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import tempfile

    from extraction import services

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    started, release, finished = Event(), Event(), Event()

    def slow_validation(
        stream: BinaryIO, destination: Path, limits: UploadSettings
    ) -> Path:
        """Keep archive work in flight while its caller is cancelled.

        Args:
            stream: Uploaded ZIP.
            destination: Request's temporary directory.
            limits: Archive resource ceilings.
        Returns:
            Extracted package directory.
        Raises:
            RuntimeError: Test synchronization failed.
        """
        started.set()
        if not release.wait(5):
            raise RuntimeError("Test did not release archive worker")
        result = real_validate_and_extract(stream, destination, limits)
        finished.set()
        return result

    monkeypatch.setattr(services, "validate_and_extract", slow_validation)

    async def scenario() -> None:
        async with database() as pool:
            task = asyncio.create_task(
                ExtractionService(sessions(pool), UploadSettings()).ingest_package(
                    BytesIO(package_zip())
                )
            )
            try:
                assert await asyncio.to_thread(started.wait, 5)
                task.cancel()
                await asyncio.sleep(0)
                assert list(tmp_path.glob("clarifin-ingest-*"))
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert finished.is_set()
            assert not list(tmp_path.glob("clarifin-ingest-*"))
            async with raw_connection(pool) as connection:
                assert await connection.fetchval("SELECT count(*) FROM filing") == 0

    asyncio.run(scenario())


def test_worker_failing_after_cancellation_is_logged_and_cleaned_up(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import tempfile

    from extraction import services

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    started, release = Event(), Event()

    def failing_validation(
        stream: BinaryIO, destination: Path, limits: UploadSettings
    ) -> Path:
        """Fail archive work only after its caller has been cancelled."""
        started.set()
        release.wait(5)
        raise OSError("worker failed")

    monkeypatch.setattr(services, "validate_and_extract", failing_validation)

    async def scenario() -> None:
        async with database() as pool:
            task = asyncio.create_task(
                ExtractionService(sessions(pool), UploadSettings()).ingest_package(
                    BytesIO(package_zip())
                )
            )
            try:
                assert await asyncio.to_thread(started.wait, 5)
                task.cancel()
                await asyncio.sleep(0)
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not list(tmp_path.glob("clarifin-ingest-*"))

    with caplog.at_level(logging.ERROR, logger="extraction.services"):
        asyncio.run(scenario())

    [record] = caplog.records
    assert record.msg == "ingest_cancellation_failed"
    assert record.exc_info is not None


@pytest.mark.parametrize(
    "error,status,code",
    [
        (ConnectionRefusedError(), 503, "SERVICE_UNAVAILABLE"),
        (TimeoutError(), 503, "SERVICE_UNAVAILABLE"),
        (socket.gaierror(), 503, "SERVICE_UNAVAILABLE"),
        (OSError(errno.ENOSPC, "No space left on device"), 503, "SERVICE_UNAVAILABLE"),
        (FileNotFoundError(errno.ENOENT, "missing"), 500, "INGEST_FAILED"),
        (PermissionError(errno.EACCES, "denied"), 500, "INGEST_FAILED"),
        (IsADirectoryError(errno.EISDIR, "directory"), 500, "INGEST_FAILED"),
    ],
)
def test_os_error_is_unavailable_only_for_infrastructure(
    error: OSError,
    status: int,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import tempfile

    from extraction import services

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def failing_parser(package: Path) -> ExtractedPackage:
        """Raise the configured OS error from inside the ingest flow."""
        raise error

    monkeypatch.setattr(services, "extract_package", failing_parser)

    async def scenario() -> None:
        async with database() as pool:
            result = await upload(application(pool), package_zip())
            assert result.status == status
            assert json.loads(result.body)["error"]["code"] == code
        assert not list(tmp_path.glob("clarifin-ingest-*"))

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "sqlstate,status,code",
    [
        ("08006", 503, "SERVICE_UNAVAILABLE"),  # connection_failure
        ("53300", 503, "SERVICE_UNAVAILABLE"),  # too_many_connections
        ("57P01", 503, "SERVICE_UNAVAILABLE"),  # admin_shutdown
        ("57P03", 503, "SERVICE_UNAVAILABLE"),  # cannot_connect_now
        ("23514", 500, "INGEST_FAILED"),  # check_violation
        ("42501", 500, "INGEST_FAILED"),  # insufficient_privilege
    ],
)
def test_database_server_error_is_classified_by_sqlstate(
    sqlstate: str,
    status: int,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    async def scenario() -> None:
        async with database() as pool:
            async with raw_connection(pool) as connection:
                # The real server raises this SQLSTATE through asyncpg mid-insert.
                await connection.execute(
                    f"""
                    CREATE FUNCTION pg_temp.reject_filing() RETURNS trigger
                    LANGUAGE plpgsql AS $$
                    BEGIN
                        RAISE EXCEPTION 'simulated server failure'
                            USING ERRCODE = '{sqlstate}';
                    END $$;
                    CREATE TRIGGER reject_filing BEFORE INSERT ON filing
                    FOR EACH ROW EXECUTE FUNCTION pg_temp.reject_filing();
                    """
                )
            result = await upload(application(pool), package_zip())
            assert result.status == status
            assert json.loads(result.body)["error"]["code"] == code
            assert b"simulated" not in result.body
            async with raw_connection(pool) as connection:
                for table in ("filing", "role", "fact", "disclosure"):
                    assert (
                        await connection.fetchval(f"SELECT count(*) FROM {table}") == 0
                    )
        assert not list(tmp_path.glob("clarifin-ingest-*"))

    asyncio.run(scenario())


def test_unreachable_database_answers_service_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    async def scenario() -> None:
        refused = await create_database_engine(
            DatabaseSettings(
                database_url="postgresql://clarifin:secret@127.0.0.1:1/clarifin",
                db_pool_min_size=0,
            )
        )
        try:
            result = await upload(application(refused), package_zip())
        finally:
            await refused.dispose()
        assert result.status == 503
        assert json.loads(result.body)["error"]["code"] == "SERVICE_UNAVAILABLE"
        assert b"secret" not in result.body

        async with database() as pool:
            async with pool.connect() as connection:
                pid = await connection.scalar(text("SELECT pg_backend_pid()"))
            # Kill the pooled backend from a second session while it sits idle.
            killer = await create_database_engine(DatabaseSettings())
            try:
                async with raw_connection(killer) as connection:
                    assert await connection.fetchval(
                        "SELECT pg_terminate_backend($1)", pid
                    )
            finally:
                await killer.dispose()
            result = await upload(application(pool), package_zip())
            assert result.status == 503
            assert json.loads(result.body)["error"]["code"] == "SERVICE_UNAVAILABLE"
        assert not list(tmp_path.glob("clarifin-ingest-*"))

    asyncio.run(scenario())
