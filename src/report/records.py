"""Domain records passed between issuer search, period planning and resolution."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Issuer:
    """One issuer known from stored filings, under its newest filed name."""

    ticker: str
    entity_name: str


@dataclass(frozen=True)
class IssuerCandidate:
    """An issuer returned by search, with its spelling-similarity score from 0 to 1."""

    ticker: str
    entity_name: str
    score: float


@dataclass(frozen=True)
class YearPlan:
    """Requested fiscal years split into those with an annual filing and those without."""

    fiscal_years: tuple[int, ...]
    available: tuple[int, ...]
    missing: tuple[int, ...]
