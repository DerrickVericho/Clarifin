"""Typed persistence inputs, ingestion results and watched-file stamps."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from shared.models.financial_report import Disclosure, Fact, Filing, Role


@dataclass(frozen=True, slots=True)
class ChildRecords:
    """The three kinds of child record produced from parsed facts."""

    roles: tuple[Role, ...]
    facts: tuple[Fact, ...]
    disclosures: tuple[Disclosure, ...]


@dataclass(frozen=True, slots=True)
class RowCounts:
    """Actual child counts associated with a stored filing."""

    roles: int
    numeric_facts: int
    disclosures: int


@dataclass(frozen=True, slots=True)
class StoredFiling:
    """Stored filing and ingestion outcome independent of HTTP serialization."""

    filing: Filing
    stored: RowCounts
    status: Literal["ingested", "duplicate"]

    @property
    def filing_id(self) -> int:
        """Expose the stored primary key to the endpoint."""
        return self.filing.id

    @property
    def source_sha256(self) -> str:
        """Expose the content identity to the endpoint."""
        return self.filing.source_sha256

    @property
    def ingested_at(self) -> datetime:
        """Expose the original ingestion time to the endpoint."""
        return self.filing.ingested_at

    @property
    def warnings(self) -> tuple[str, ...]:
        """Expose parsed filing warnings to the endpoint."""
        return tuple(self.filing.warnings)


@dataclass(frozen=True, slots=True)
class FileStamp:
    """Size and modification time of one file at one moment."""

    size: int
    modified_ns: int
