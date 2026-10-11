"""API and repository integration against the real PostgreSQL container."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from threading import Event
from typing import BinaryIO
from zipfile import ZIP_DEFLATED, ZipFile

import asyncpg
import pytest
from fastapi import FastAPI
from starlette.types import Message, Scope

from extraction import repositories
from extraction.archive import UploadLimits
from extraction.archive import extract_archive as real_extract_archive
from extraction.parser.models import ExtractedPackage
from extraction.parser.package import extract_package
from extraction.router import UploadBodyLimitMiddleware, router
from extraction.schemas import IngestResult
from extraction.services import ingest_package, persist_package
from shared.config.db import DatabaseSettings, create_connection_pool

ROOT = Path(__file__).resolve().parents[1]


@asynccontextmanager
async def database() -> AsyncIterator[asyncpg.Pool]:
    """Provide session-local tables in real Postgres without touching application data.

    Yields:
        Pool with one connection and temporary copies of the authoritative tables.
    """
    settings = replace(DatabaseSettings.from_environment(), min_size=0, max_size=1)
    pool = await create_connection_pool(settings)
    try:
        async with pool.acquire() as connection:
            # Temporary tables shadow public tables and vanish when this session closes.
            await connection.execute(
                (ROOT / "db/schema.sql")
                .read_text()
                .replace("CREATE TABLE", "CREATE TEMP TABLE")
            )
        yield pool
    finally:
        await pool.close()


def package_zip(
    ticker: str = "BBCA", *, revised: bool = False, wrapper: bool = False
) -> bytes:
    """Build uploads from samples at test time.

    Args:
        ticker: Sample name.
        revised: Change one disclosure while keeping issuer and period.
        wrapper: Place files inside an optional directory.
    Returns:
        ZIP bytes.
    """
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / "data-sample" / f"{ticker}XBRL").iterdir()):
            content = path.read_bytes()
            if revised and path.name == "4322000.html":
                assert b"49,765,390" in content
                content = content.replace(b"49,765,390", b"49,765,391", 1)
            archive.writestr(("wrapper/" if wrapper else "") + path.name, content)
    return stream.getvalue()


@dataclass
class HTTPResult:
    """Captured ASGI HTTP result."""

    status: int
    body: bytes


async def request(
    app: FastAPI,
    body: bytes,
    *,
    content_type: str,
    method: str = "POST",
    path: str = "/filings",
) -> HTTPResult:
    """Send real ASGI messages through the application and collect its response.

    Args:
        app: FastAPI application under test.
        body: Request bytes sent in small chunks without Content-Length.
        content_type: HTTP body media type.
        method: HTTP method.
        path: Request path.
    Returns:
        HTTP response status and body.
    """
    position = 0
    status = 0
    output = bytearray()
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", content_type.encode())],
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
        elif message["type"] == "http.response.body":
            output.extend(message.get("body", b""))

    await app(scope, receive, send)
    return HTTPResult(status, bytes(output))


async def upload(app: FastAPI, archive: bytes, *, field: str = "file") -> HTTPResult:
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
        app, body, content_type="multipart/form-data; boundary=boundary"
    )


def application(pool: asyncpg.Pool, limits: UploadLimits | None = None) -> FastAPI:
    """Build the production upload boundary with real database state.

    Args:
        pool: PostgreSQL pool with isolated temporary tables.
        limits: Test upload ceilings.
    Returns:
        Application using the production router and body limiter.
    """
    app = FastAPI()
    app.state.db_pool = pool
    app.state.upload_limits = limits or UploadLimits()
    app.add_middleware(UploadBodyLimitMiddleware)
    app.include_router(router)
    return app


def test_api_insert_duplicate_revision_and_concurrent_duplicate() -> None:
    async def scenario() -> None:
        async with database() as pool:
            app = application(pool)
            archive = package_zip()
            response = await upload(app, archive)
            assert response.status == 201, response.body
            first = IngestResult.model_validate_json(response.body)
            assert first.filing.ticker == "BBCA"
            assert first.stored.numeric_facts == 1478
            assert first.stored.disclosures == 39
            assert first.stored.roles > 0
            duplicate = await upload(app, package_zip(wrapper=True))
            assert duplicate.status == 200
            assert (
                IngestResult.model_validate_json(duplicate.body).filing_id
                == first.filing_id
            )
            revision = await upload(app, package_zip(revised=True))
            assert revision.status == 201
            revised = IngestResult.model_validate_json(revision.body)
            assert revised.filing == first.filing
            assert revised.filing_id != first.filing_id
            both = await asyncio.gather(
                upload(app, package_zip("BFIN")), upload(app, package_zip("BFIN"))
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
            async with pool.acquire() as connection:
                assert await connection.fetchval("SELECT count(*) FROM filing") == 3
                assert (
                    await connection.fetchval(
                        "SELECT count(*) FROM fact WHERE filing_id=$1", first.filing_id
                    )
                    == 1478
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
                existing = await repositories.find_filing(
                    connection, first.source_sha256
                )
                assert existing is not None and existing.status == "duplicate"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "ticker,numeric,text",
    [
        ("ASII", 1917, 184),
        ("BBCA", 1478, 39),
        ("BFIN", 231, 99),
        ("BSDE", 364, 111),
        ("PANS", 156, 23),
        ("PNLF", 180, 0),
        ("PTPP", 258, 0),
    ],
)
def test_all_samples_persist_against_schema(
    ticker: str, numeric: int, text: int
) -> None:
    async def scenario() -> None:
        async with database() as pool:
            result = await ingest_package(
                pool, BytesIO(package_zip(ticker)), UploadLimits()
            )
            assert result.status == "ingested"
            assert result.stored.numeric_facts == numeric
            assert result.stored.disclosures == text
            assert result.filing.ticker == ticker
            assert not result.warnings

    asyncio.run(scenario())


@pytest.mark.parametrize("broken_table", ["role", "fact", "disclosure"])
def test_constraint_failure_rolls_back_all_four_tables(broken_table: str) -> None:
    async def scenario() -> None:
        original = extract_package(ROOT / "data-sample/BBCAXBRL")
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
            with pytest.raises((asyncpg.PostgresError, asyncpg.DataError)):
                await persist_package(pool, broken)
            async with pool.acquire() as connection:
                for table in ("filing", "role", "fact", "disclosure"):
                    assert (
                        await connection.fetchval(f"SELECT count(*) FROM {table}") == 0
                    )
            result = await persist_package(pool, original)
            assert result.status == "ingested"
            assert (await persist_package(pool, original)).status == "duplicate"

    asyncio.run(scenario())


def test_api_errors_limits_warnings_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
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
            stream = BytesIO()
            with ZipFile(stream, "w") as archive:
                archive.writestr("1210000.html", "empty")
            result = await upload(app, stream.getvalue())
            assert result.status == 400
            assert json.loads(result.body)["error"]["code"] == "MISSING_DEI"
            invalid_filing = BytesIO()
            with ZipFile(invalid_filing, "w") as archive:
                archive.writestr(
                    "1000000.html",
                    (ROOT / "data-sample/BBCAXBRL/1000000.html").read_bytes(),
                )
                archive.writestr("7210000.html", "unsupported entry point")
            rejected = await upload(app, invalid_filing.getvalue())
            assert rejected.status == 422
            assert json.loads(rejected.body)["error"]["code"] == "INVALID_FILING"
            small = application(pool, UploadLimits(compressed_bytes=10))
            assert (await upload(small, package_zip())).status == 413
            assert (
                await request(
                    small, b"x" * (65536 + 11), content_type="application/zip"
                )
            ).status == 413
            original = extract_package(ROOT / "data-sample/BBCAXBRL")
            warning_package = replace(
                original, filing=replace(original.filing, warnings=("example warning",))
            )
            assert (await persist_package(pool, warning_package)).warnings == (
                "example warning",
            )
            assert (
                await ingest_package(pool, BytesIO(package_zip()), UploadLimits())
            ).warnings == ("example warning",)
            assert not list(tmp_path.glob("clarifin-ingest-*"))
        unavailable = await upload(app, package_zip("BFIN"))
        assert unavailable.status == 503
        assert b"password" not in unavailable.body
        assert not list(tmp_path.glob("clarifin-ingest-*"))

    asyncio.run(scenario())


def test_api_database_constraint_error_is_safe_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import tempfile

    from extraction import services

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    original = extract_package(ROOT / "data-sample/BBCAXBRL")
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
            async with pool.acquire() as connection:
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

    def slow_archive(stream: BinaryIO, destination: Path, limits: UploadLimits) -> Path:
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
        result = real_extract_archive(stream, destination, limits)
        finished.set()
        return result

    monkeypatch.setattr(services, "extract_archive", slow_archive)

    async def scenario() -> None:
        async with database() as pool:
            task = asyncio.create_task(
                ingest_package(pool, BytesIO(package_zip()), UploadLimits())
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
            async with pool.acquire() as connection:
                assert await connection.fetchval("SELECT count(*) FROM filing") == 0

    asyncio.run(scenario())
