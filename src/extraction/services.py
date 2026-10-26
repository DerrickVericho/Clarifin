"""Ingest uploads and commit extracted filings."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

from fastapi import Request, UploadFile
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.concurrency import run_in_threadpool

from extraction.errors import (
    FilingValidationException,
    IngestFailedException,
    IngestUnavailableException,
    InvalidUploadRequestException,
    RoleIdentityException,
)
from extraction.parser.extract import extract_package
from extraction.parser.hashing import package_sha256
from extraction.parser.models import ExtractedPackage, ParsedFact
from extraction.records import ChildRecords, StoredFiling
from extraction.repositories import FilingRepository
from extraction.validation import validate_and_extract
from shared.config.settings import UploadSettings
from shared.exceptions.errors import AppException
from shared.models.financial_report import Disclosure, Fact, Role


async def _run_blocking[**P, T](
    function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    """Wait for offloaded file work before allowing cancellation cleanup."""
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


class ExtractionService:
    """Ingest one filing using the configured database and upload limits."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession] | None,
        limits: UploadSettings,
    ) -> None:
        """Keep resources for the ingestion flow."""
        self.repository = FilingRepository(sessions) if sessions is not None else None
        self.limits = limits

    async def ingest_upload(self, request: Request, file: UploadFile) -> StoredFiling:
        """Validate one multipart upload and translate ingest failures."""
        try:
            form = await request.form()
            if len(form.multi_items()) != 1 or form.get("file") is not file:
                raise InvalidUploadRequestException()
            self._require_repository(self.repository)

            return await self.ingest_package(file.file)
        except AppException:
            raise
        except (
            InterfaceError,
            OperationalError,
            PoolTimeoutError,
            OSError,
            TimeoutError,
        ) as exc:
            raise IngestUnavailableException() from exc
        except Exception as exc:
            raise IngestFailedException() from exc
        finally:
            await file.close()

    async def ingest_package(self, stream: BinaryIO) -> StoredFiling:
        """Validate, unpack, deduplicate, parse and persist one package."""
        repository = self._require_repository(self.repository)

        with TemporaryDirectory(prefix="clarifin-ingest-") as temporary:
            directory = Path(temporary)
            await _run_blocking(validate_and_extract, stream, directory, self.limits)
            source_hash = await _run_blocking(package_sha256, directory)
            async with repository.sessions() as session:
                existing = await repository.find_filing(session, source_hash)
            if existing is not None:
                return existing

            parsed = await _run_blocking(extract_package, directory)
            return await self.persist_package(parsed)

    async def persist_package(self, package: ExtractedPackage) -> StoredFiling:
        """Commit a complete package or return its existing duplicate."""
        repository = self._require_repository(self.repository)

        async with repository.sessions() as session, session.begin():
            filing_id = await repository.insert_filing(session, package.filing)
            if filing_id is not None:
                records = shape_children(package.facts, filing_id)
                await repository.insert_children(session, records)
            result = await repository.find_filing(session, package.filing.source_sha256)
            if result is None:
                raise RuntimeError("Persisted filing summary is unavailable")
            if filing_id is not None:
                result = replace(result, status="ingested")
        return result

    @staticmethod
    def _require_repository(
        repository: FilingRepository | None,
    ) -> FilingRepository:
        """Return the repository or raise if database access is unavailable."""
        if repository is None:
            raise OSError("Database session factory is unavailable")
        return repository


def shape_children(facts: Sequence[ParsedFact], filing_id: int) -> ChildRecords:
    """Collapse roles and partition numeric and text facts for persistence."""
    roles: dict[str, tuple[str, str]] = {}
    numbers: list[Fact] = []
    disclosures: list[Disclosure] = []
    for fact in facts:
        if fact.role_title is None:
            raise RoleIdentityException(f"Role title missing for {fact.role_code}")
        identity = (fact.role_title, fact.statement)
        if fact.role_code in roles and roles[fact.role_code] != identity:
            raise RoleIdentityException(f"Conflicting role identity: {fact.role_code}")
        roles[fact.role_code] = identity
        if (fact.numeric is None) == (fact.text is None):
            raise FilingValidationException(
                "A fact must contain exactly one of number or text"
            )
        if fact.numeric is not None:
            numbers.append(
                Fact(
                    filing_id=filing_id,
                    role_code=fact.role_code,
                    concept=fact.concept,
                    members=list(fact.members),
                    is_instant=fact.is_instant,
                    label=fact.label,
                    unit=fact.numeric.unit,
                    raw_text=fact.numeric.raw_text,
                    raw_scale=fact.numeric.raw_scale,
                    raw_sign=fact.numeric.raw_sign,
                    value=fact.numeric.value,
                )
            )
        elif fact.text is not None:
            disclosures.append(
                Disclosure(
                    filing_id=filing_id,
                    role_code=fact.role_code,
                    concept=fact.concept,
                    members=list(fact.members),
                    is_instant=fact.is_instant,
                    label=fact.label,
                    text=fact.text,
                )
            )
    role_records = tuple(
        Role(filing_id=filing_id, role_code=code, role_title=title, statement=statement)
        for code, (title, statement) in sorted(roles.items())
    )
    return ChildRecords(role_records, tuple(numbers), tuple(disclosures))
