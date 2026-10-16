"""Typed records used while parsing an XBRL package."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Period:
    """Resolved period carried by a context name."""

    start: date | None
    end: date | None
    is_instant: bool


@dataclass(frozen=True, slots=True)
class Numeric:
    """Exact number and its as-filed audit trail."""

    unit: str
    raw_text: str
    raw_scale: int
    raw_sign: int
    value: Decimal


@dataclass(frozen=True, slots=True)
class ParsedFact:
    """A surviving tagged element with role and grid provenance."""

    role_code: str
    role_title: str | None
    statement: str
    concept: str
    label: str | None
    members: tuple[str, ...]
    is_instant: bool
    numeric: Numeric | None
    text: str | None


@dataclass(frozen=True, slots=True)
class ParsedFiling:
    """Filing metadata before the database generates identity and timestamp."""

    source_sha256: str
    ticker: str
    entity_name: str
    fiscal_year: int
    quarter: int
    entry_point: str
    entity_main_industry: str
    sector: str
    subsector: str
    industry: str
    subindustry: str
    controlling_shareholder: str | None
    currency: str
    conversion_rate: Decimal | None
    level_of_rounding: str
    audit_status: str
    auditor_opinion: str | None
    warnings: tuple[str, ...] = ()


@dataclass(slots=True)
class Statistics:
    """Run diagnostics, separate from persisted filing metadata."""

    facts_tagged: int = 0
    facts_nil_skipped: int = 0
    facts_unresolved_skipped: int = 0
    facts_prior_period_skipped: int = 0
    facts_duplicates_collapsed: int = 0
    facts_dimensional_seen: int = 0
    facts_emitted: int = 0
    facts_plain: int = 0
    facts_dimensional: int = 0
    facts_text: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ExtractedPackage:
    """Complete parser result before persistence."""

    filing: ParsedFiling
    facts: tuple[ParsedFact, ...]
    statistics: Statistics
