"""Domain records passed between issuer search, period planning and resolution."""

from dataclasses import dataclass

from langchain_openai import ChatOpenAI

from shared.config.llm import LLMProvider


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


@dataclass(frozen=True, order=True)
class Period:
    """One filed reporting period; quarter 4 is the annual filing."""

    fiscal_year: int
    quarter: int


@dataclass(frozen=True)
class YearPlan:
    """Requested fiscal years split by annual filing, plus any newer interim period."""

    fiscal_years: tuple[int, ...]
    available: tuple[int, ...]
    missing: tuple[int, ...]
    latest_interim: Period | None


@dataclass(frozen=True)
class ProviderClient:
    """A chat model together with the provider it talks to."""

    provider: LLMProvider
    llm: ChatOpenAI
