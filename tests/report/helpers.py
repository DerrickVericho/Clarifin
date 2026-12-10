"""Filing rows seeded straight into the test database for report tests."""

import hashlib

import asyncpg


async def seed_filing(
    connection: asyncpg.Connection,
    ticker: str,
    entity_name: str,
    fiscal_year: int,
    quarter: int,
) -> None:
    """Insert one filing row with fixed values in every other required column."""
    digest = hashlib.sha256(f"{ticker}{fiscal_year}{quarter}".encode()).hexdigest()
    await connection.execute(
        "INSERT INTO filing (source_sha256, ticker, entity_name, fiscal_year, quarter, "
        "entry_point, entity_main_industry, sector, subsector, industry, subindustry, "
        "currency, level_of_rounding, audit_status) "
        "VALUES ($1, $2, $3, $4, $5, 'A', 'x', 'x', 'x', 'x', 'x', 'IDR', 'x', 'x')",
        digest,
        ticker,
        entity_name,
        fiscal_year,
        quarter,
    )
