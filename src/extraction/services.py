"""Package ingestion decisions and transaction boundary."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

import asyncpg
from starlette.concurrency import run_in_threadpool

from extraction import repositories
from extraction.archive import UploadLimits, extract_archive
from extraction.parser.models import ExtractedPackage
from extraction.parser.package import extract_package, package_sha256
from extraction.parser.shaping import shape_children


async def _run_blocking[**P, T](
    function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    """Wait for offloaded file work before allowing cancellation cleanup.

    Args:
        function: Blocking archive or parser operation.
        args: Positional operation arguments.
        kwargs: Keyword operation arguments.
    Returns:
        Operation result.
    Raises:
        asyncio.CancelledError: Caller cancelled, after file work has stopped.
        Exception: The underlying operation failed.
    """
    work = asyncio.create_task(run_in_threadpool(function, *args, **kwargs))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        # asyncio task cancellation must not remove a directory while a worker
        # still reads or writes it. Preserve cancellation even if the worker fails.
        while not work.done():
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError:
                continue
            except Exception:
                logging.getLogger(__name__).exception(
                    "Blocking ingest work failed during cancellation"
                )
                break
        if not work.cancelled():
            work.exception()
        raise


async def persist_package(
    pool: asyncpg.Pool, package: ExtractedPackage
) -> repositories.StoredFiling:
    """Commit a complete package or return the existing duplicate summary.

    Args:
        pool: Application's asynchronous PostgreSQL pool.
        package: Parsed filing and its surviving facts.
    Returns:
        Committed summary including actual child counts.
    Raises:
        PackageError: Row shaping rejects inconsistent records.
        asyncpg.PostgresError: A database operation fails and is rolled back.
        RuntimeError: A persisted parent cannot be read back.
    """
    async with pool.acquire(timeout=5) as connection:
        async with connection.transaction():
            filing_id = await repositories.insert_filing(connection, package.filing)
            if filing_id is not None:
                rows = shape_children(package.facts, filing_id)
                await repositories.insert_children(connection, rows)
            result = await repositories.find_filing(
                connection, package.filing.source_sha256
            )
            if result is None:
                raise RuntimeError("Persisted filing summary is unavailable")
            if filing_id is not None:
                result = replace(result, status="ingested")
        return result


async def ingest_package(
    pool: asyncpg.Pool, stream: BinaryIO, limits: UploadLimits
) -> repositories.StoredFiling:
    """Validate, unpack, deduplicate, parse and persist one upload.

    Args:
        pool: Application database pool.
        stream: Seekable uploaded ZIP file.
        limits: Upload and extraction resource limits.
    Returns:
        Completed ingest or duplicate result after commit.
    Raises:
        PackageError: Archive or extraction validation fails.
        asyncpg.PostgresError: Database access fails.
        OSError: Temporary storage is unavailable.
    """
    with TemporaryDirectory(prefix="clarifin-ingest-") as temporary:
        directory = Path(temporary)
        await _run_blocking(extract_archive, stream, directory, limits)
        source_hash = await _run_blocking(package_sha256, directory)
        async with pool.acquire(timeout=5) as connection:
            existing = await repositories.find_filing(connection, source_hash)
        if existing is not None:
            return existing
        parsed = await _run_blocking(extract_package, directory)
        return await persist_package(pool, parsed)
