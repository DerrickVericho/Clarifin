"""Stored financial-report records and the ingestion response boundary."""

from datetime import UTC, datetime
from decimal import Decimal

from extraction.records import RowCounts, StoredFiling
from extraction.schemas import IngestResult
from shared.models.financial_report import (
    Disclosure,
    Fact,
    Filing,
    Role,
)


def test_models_match_database_identity_and_api_summary() -> None:
    """Keep stored identity in shared models while preserving the API shape."""
    timestamp = datetime(2026, 10, 13, tzinfo=UTC)
    filing = Filing(
        id=42,
        source_sha256="a" * 64,
        ingested_at=timestamp,
        ticker="SAMPLE",
        entity_name="Sample Issuer",
        fiscal_year=2026,
        quarter=2,
        entry_point="1",
        entity_main_industry="sample",
        sector="sample",
        subsector="sample",
        industry="sample",
        subindustry="sample",
        controlling_shareholder=None,
        currency="IDR",
        conversion_rate=Decimal(1),
        level_of_rounding="units",
        audit_status="unaudited",
        auditor_opinion=None,
        warnings=["sample warning"],
    )
    result = StoredFiling(
        filing=filing,
        stored=RowCounts(roles=1, numeric_facts=2, disclosures=3),
        status="ingested",
    )
    response = IngestResult.model_validate(result, from_attributes=True)
    assert response.filing_id == filing.id
    assert response.source_sha256 == filing.source_sha256
    assert response.ingested_at == filing.ingested_at
    assert response.filing.ticker == filing.ticker
    assert response.warnings == ["sample warning"]
    assert response.stored.numeric_facts == 2
    assert {column.name for column in Role.__table__.primary_key} == {
        "filing_id",
        "role_code",
    }
    assert {column.name for column in Fact.__table__.primary_key} == {"id"}
    assert {column.name for column in Disclosure.__table__.primary_key} == {"id"}
