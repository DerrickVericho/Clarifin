import asyncio

from report.agents.issuers import normalize_name, search_issuers
from report.records import Issuer, Period
from report.repositories import IssuerRepository
from tests.extraction.test_ingest import database, raw_connection, sessions
from tests.report.helpers import seed_filing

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


def test_repository_lists_latest_name_and_filed_periods() -> None:
    async def scenario() -> None:
        async with database() as engine:
            async with raw_connection(engine) as connection:
                await seed_filing(connection, "AAAA", "PT Lama Tbk.", 2022, 4)
                await seed_filing(connection, "AAAA", "PT Baru Tbk.", 2024, 4)
                await seed_filing(connection, "AAAA", "PT Baru Tbk.", 2025, 2)

            repository = IssuerRepository(sessions(engine))
            async with repository.sessions() as session:
                assert await repository.list_issuers(session) == [
                    Issuer("AAAA", "PT Baru Tbk.")
                ]
                assert await repository.filed_periods(session, "AAAA") == [
                    Period(2022, 4),
                    Period(2024, 4),
                    Period(2025, 2),
                ]

    asyncio.run(scenario())
