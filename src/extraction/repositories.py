"""Asynchronous SQLAlchemy queries for the financial-report tables."""

from dataclasses import asdict

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from extraction.parser.models import ParsedFiling
from extraction.records import ChildRecords, RowCounts, StoredFiling
from shared.models.financial_report import Disclosure, Fact, Filing, Role


async def find_filing(session: AsyncSession, source_sha256: str) -> StoredFiling | None:
    """Fetch a stored filing and its actual child counts by package identity."""
    role_count = (
        select(func.count(Role.role_code))
        .where(Role.filing_id == Filing.id)
        .correlate(Filing)
        .scalar_subquery()
    )
    fact_count = (
        select(func.count(Fact.id))
        .where(Fact.filing_id == Filing.id)
        .correlate(Filing)
        .scalar_subquery()
    )
    disclosure_count = (
        select(func.count(Disclosure.id))
        .where(Disclosure.filing_id == Filing.id)
        .correlate(Filing)
        .scalar_subquery()
    )
    result = await session.execute(
        select(Filing, role_count, fact_count, disclosure_count).where(
            Filing.source_sha256 == source_sha256
        )
    )
    row = result.one_or_none()
    if row is None:
        return None
    filing, roles, numeric_facts, disclosures = row
    return StoredFiling(
        filing=filing,
        stored=RowCounts(
            roles=roles, numeric_facts=numeric_facts, disclosures=disclosures
        ),
    )


async def insert_filing(session: AsyncSession, filing: ParsedFiling) -> int | None:
    """Insert a filing unless its hash exists and return its generated ID."""
    values = asdict(filing)
    values["warnings"] = list(filing.warnings)
    statement = (
        insert(Filing)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[Filing.source_sha256])
        .returning(Filing.id)
    )
    return await session.scalar(statement)


async def insert_children(session: AsyncSession, records: ChildRecords) -> None:
    """Insert child records in foreign-key order within the caller's transaction."""
    session.add_all(records.roles)
    await session.flush()
    session.add_all((*records.facts, *records.disclosures))
    await session.flush()
