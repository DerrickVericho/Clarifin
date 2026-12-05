"""Public HTTP schemas for filing ingestion, and the watcher's failure note."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class FilingSummary(BaseModel):
    """Issuer and period identified from the filing."""

    ticker: str
    entity_name: str
    fiscal_year: int
    quarter: int


class StoredCounts(BaseModel):
    """Actual stored row counts excluding the single parent."""

    roles: int
    numeric_facts: int
    disclosures: int


class IngestResult(BaseModel):
    """Committed filing summary, also returned for duplicate uploads."""

    status: Literal["ingested", "duplicate"]
    filing_id: int
    source_sha256: str
    ingested_at: datetime
    filing: FilingSummary
    stored: StoredCounts
    warnings: list[str]


class FailureNote(BaseModel):
    """Why one file was moved to the failed folder."""

    status_code: int | None
    code: str | None
    message: str | None
