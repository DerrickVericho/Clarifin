"""Pydantic shapes for the LLM's structured answers and the report HTTP contract."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from report.records import Period

IntentStatus = Literal["resolved", "ambiguous", "not_found", "not_a_report"]


class LastYears(BaseModel):
    """A number of most recent years, as in "the last 5 years"."""

    model_config = ConfigDict(extra="forbid")

    years_count: int = Field(ge=1, le=10)


class YearRange(BaseModel):
    """First and last calendar year, both written by the user, as in "2021 to 2024"."""

    model_config = ConfigDict(extra="forbid")

    start_year: int
    end_year: int

    @model_validator(mode="after")
    def _reject_reversed_range(self) -> YearRange:
        """Reject a range that ends before it starts."""
        if self.start_year > self.end_year:
            raise ValueError("start_year must not be after end_year")
        return self


class RequestIntent(BaseModel):
    """What the LLM read from a report request: the chosen issuer and the span asked for."""

    status: IntentStatus
    ticker: str | None = None
    # One field, not three: small models fill every field they see, so a count beside a
    # range came back with both set and the whole answer was refused.
    span: LastYears | YearRange | None = Field(
        default=None, description="null when the user states no years"
    )

    @model_validator(mode="after")
    def _reject_missing_ticker(self) -> RequestIntent:
        """Reject a resolved intent that names no ticker."""
        if self.status == "resolved" and not self.ticker:
            raise ValueError("a resolved intent needs a ticker")
        return self


class SearchIssuersArgs(BaseModel):
    """Arguments the LLM passes to the issuer search tool."""

    query: str = Field(min_length=1, max_length=200)


class ResolveRequestBody(BaseModel):
    """A free-text report request as the user wrote it."""

    text: str = Field(min_length=1, max_length=500)


class ResolvedRequest(BaseModel):
    """A report request bound to one stored issuer, concrete fiscal years and any newer interim."""

    ticker: str
    entity_name: str
    fiscal_years: list[int]
    available_fiscal_years: list[int]
    missing_fiscal_years: list[int]
    latest_interim: Period | None
