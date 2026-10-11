"""Parameterized SQL for the four filing tables."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

import asyncpg
from asyncpg.pool import PoolConnectionProxy

from extraction.parser.models import Filing
from extraction.parser.shaping import (
    DISCLOSURE_COLUMNS,
    FACT_COLUMNS,
    FILING_COLUMNS,
    ROLE_COLUMNS,
    ChildRows,
    to_filing_row,
)


@dataclass(frozen=True, slots=True)
class FilingIdentity:
    """Issuer and reporting period read from a stored parent."""

    ticker: str
    entity_name: str
    fiscal_year: int
    quarter: int


@dataclass(frozen=True, slots=True)
class RowCounts:
    """Actual child counts associated with a stored parent."""

    roles: int
    numeric_facts: int
    disclosures: int


@dataclass(frozen=True, slots=True)
class StoredFiling:
    """Database result independent of HTTP serialization."""

    filing_id: int
    source_sha256: str
    ingested_at: datetime
    filing: FilingIdentity
    stored: RowCounts
    warnings: tuple[str, ...]
    status: Literal["ingested", "duplicate"] = "duplicate"


def _insert_sql(table: str, columns: tuple[str, ...]) -> str:
    """Build placeholders for internal, constant SQL identifiers.

    Args:
        table: Trusted table constant.
        columns: Trusted column constants.
    Returns:
        Parameterized INSERT command.
    """
    return f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(f'${i}' for i in range(1, len(columns) + 1))})"


async def find_filing(
    connection: asyncpg.Connection | PoolConnectionProxy, source_sha256: str
) -> StoredFiling | None:
    """Fetch an existing parent and actual child counts by package identity.

    Args:
        connection: Active PostgreSQL connection.
        source_sha256: Deterministic package hash.
    Returns:
        Stored summary, or none when absent.
    Raises:
        asyncpg.PostgresError: The query fails.
    """
    row = await connection.fetchrow(
        """
        SELECT f.id, f.source_sha256, f.ingested_at, f.ticker, f.entity_name,
               f.fiscal_year, f.quarter, f.warnings,
               (SELECT count(*) FROM role WHERE filing_id=f.id) AS roles,
               (SELECT count(*) FROM fact WHERE filing_id=f.id) AS numeric_facts,
               (SELECT count(*) FROM disclosure WHERE filing_id=f.id) AS disclosures
        FROM filing f WHERE source_sha256=$1
    """,
        source_sha256,
    )
    if row is None:
        return None
    warnings = cast(list[str], json.loads(cast(str, row["warnings"])))
    return StoredFiling(
        status="duplicate",
        filing_id=cast(int, row["id"]),
        source_sha256=cast(str, row["source_sha256"]),
        ingested_at=cast(datetime, row["ingested_at"]),
        filing=FilingIdentity(
            ticker=row["ticker"],
            entity_name=row["entity_name"],
            fiscal_year=row["fiscal_year"],
            quarter=row["quarter"],
        ),
        stored=RowCounts(
            roles=row["roles"],
            numeric_facts=row["numeric_facts"],
            disclosures=row["disclosures"],
        ),
        warnings=tuple(warnings),
    )


async def insert_filing(
    connection: asyncpg.Connection | PoolConnectionProxy, filing: Filing
) -> int | None:
    """Insert the parent unless its hash already exists, returning its generated ID.

    Args:
        connection: Connection inside the service transaction.
        filing: Validated metadata.
    Returns:
        New ID, or none when a concurrent or prior upload already inserted it.
    Raises:
        asyncpg.PostgresError: PostgreSQL rejects the insert.
    """
    row = await connection.fetchrow(
        _insert_sql("filing", FILING_COLUMNS)
        + " ON CONFLICT (source_sha256) DO NOTHING RETURNING id",
        *to_filing_row(filing),
    )
    return cast(int, row["id"]) if row is not None else None


async def insert_children(
    connection: asyncpg.Connection | PoolConnectionProxy, rows: ChildRows
) -> None:
    """Insert role, numeric and disclosure argument sets in FK order.

    Args:
        connection: Connection inside the service transaction.
        rows: Shaped child records.
    Raises:
        asyncpg.PostgresError: A constraint or database operation fails.
    """
    await connection.executemany(_insert_sql("role", ROLE_COLUMNS), rows.roles)
    await connection.executemany(_insert_sql("fact", FACT_COLUMNS), rows.facts)
    await connection.executemany(
        _insert_sql("disclosure", DISCLOSURE_COLUMNS), rows.disclosures
    )
