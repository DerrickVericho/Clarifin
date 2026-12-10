"""Pydantic shapes for the LLM's structured answers and the report HTTP contract."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from report.records import Period

IntentStatus = Literal["resolved", "ambiguous", "not_found", "not_a_report"]


class RequestIntent(BaseModel):
    """What the LLM read from a report request: the chosen issuer and the span asked for."""

    status: IntentStatus
    ticker: str | None = None
    years_count: int | None = Field(default=None, ge=1, le=10)
    start_year: int | None = None
    end_year: int | None = None

    @model_validator(mode="after")
    def _reject_inconsistent_intent(self) -> RequestIntent:
        """Reject a resolved intent without ticker or a span given two ways or half-given."""
        if self.status == "resolved" and not self.ticker:
            raise ValueError("a resolved intent needs a ticker")

        if (self.start_year is None) != (self.end_year is None):
            raise ValueError("start_year and end_year must be given together")

        if self.start_year is not None and self.end_year is not None:
            if self.start_year > self.end_year:
                raise ValueError("start_year must not be after end_year")
            if self.years_count is not None:
                raise ValueError("give either years_count or a year range, not both")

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
