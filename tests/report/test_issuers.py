import asyncio
import hashlib

import asyncpg

from report.issuers import normalize_name, search_issuers
from report.records import Issuer
from report.repositories import annual_fiscal_years, list_issuers
from tests.extraction.test_ingest import database, raw_connection, sessions

ISSUERS = [
    Issuer("BMRI", "PT Bank Mandiri (Persero) Tbk."),
    Issuer("BBRI", "PT Bank Rakyat Indonesia (Persero) Tbk."),
    Issuer("BBCA", "PT Bank Central Asia Tbk."),
]


def test_normalize_drops_legal_noise() -> None:
    assert normalize_name("PT Bank Mandiri (Persero) Tbk.") == "bank mandiri"


def test_typo_still_finds_issuer_first() -> None:
    assert search_issuers(ISSUERS, "bank mandri")[0].ticker == "BMRI"


def test_short_query_matches_ticker() -> None:
    assert search_issuers(ISSUERS, "bca")[0].ticker == "BBCA"


def test_long_query_ignores_ticker() -> None:
    assert search_issuers([Issuer("SEMEN", "PT Lain Tbk.")], "semen") == []


def test_weak_query_returns_nothing() -> None:
    assert search_issuers(ISSUERS, "semen") == []


def test_at_most_five_candidates() -> None:
    many = [Issuer(f"B{i:03d}", f"PT Bank Contoh {i} Tbk.") for i in range(10)]

    assert len(search_issuers(many, "bank contoh")) == 5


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


def test_repository_lists_latest_name_and_annual_years() -> None:
    async def scenario() -> None:
        async with database() as engine:
            async with raw_connection(engine) as connection:
                await seed_filing(connection, "AAAA", "PT Lama Tbk.", 2022, 4)
                await seed_filing(connection, "AAAA", "PT Baru Tbk.", 2024, 4)
                await seed_filing(connection, "AAAA", "PT Baru Tbk.", 2025, 2)

            async with sessions(engine)() as session:
                assert await list_issuers(session) == [Issuer("AAAA", "PT Baru Tbk.")]
                assert await annual_fiscal_years(session, "AAAA") == [2022, 2024]

    asyncio.run(scenario())
